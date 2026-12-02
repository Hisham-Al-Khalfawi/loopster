# Screenshots

How the images in `docs/images/` are made (list and sizes: the screenshot list in the release plan). They show only
the demo's fictional platforms (`acme-shop`, `acme-api`).

Needs Python 3, Node.js and Playwright (`npm i playwright` in a scratch directory, then `npx playwright install
chromium`; point `NODE_PATH` at that `node_modules`). `pngquant` and `optipng` are optional.

```bash
demo=$(mktemp -d)/demo; work=$(mktemp -d)
python3 -B tools/demo/make_demo.py --out "$demo"
python3 -B kit/demo/make_demo.py run --loop "$demo/acme-shop/loop" --interval 3600 &   # stand-in runner holds S014
bash tools/screenshots/terms.sh "$demo" "$work"                                         # terminal pages
NODE_PATH=<node_modules with playwright> node tools/screenshots/shots.mjs \
  --demo "$demo" --out "$work/out" --term "$work" [--brand <dir with lobster.png and wordmark.png>]
kill %1
for f in "$work"/out/*.png; do
  pngquant --quality=70-95 --strip --force --output "docs/images/$(basename "$f")" "$f"
  optipng -quiet -o2 -strip all "docs/images/$(basename "$f")"
done
```

- `shots.mjs` starts `loop web` on port 8799 with a temporary state directory; it reads the write token from the
  server's output at run time and never writes it anywhere. `--only web-tree,term-status` redoes single images.
- Emoji (🔒, ⚙) need a colour emoji font. Without one installed, write a `fonts.conf` that includes
  `/etc/fonts/fonts.conf` and adds a `<dir>` holding one (for example Twemoji), and run with `FONTCONFIG_FILE=<it>`.
- Terminal images are the commands' real output, run in a pseudo-terminal so the colours stay, rendered by
  `ansi2html.py` (dark theme; `--theme campbell` for Windows) and captioned "rendered".
- Every new or changed image must be opened and checked before it is exported (privacy review list).
- Windows images (`docs/images/windows/`) come from the `workflow_dispatch` workflow `.github/workflows/screenshots.yml`
  on `windows-latest`: `gh workflow run screenshots.yml`, then `gh run download <run id> -n windows-screenshots`, and
  compress them as above. It copies `kit/win/*.ps1` into the demo loops, runs the stand-in runner in the same step as
  the captures (Windows ends a step's background processes), and renders `start.ps1 -Status`, `-Table` and
  `dashboard.py --once` with `ansi2html.py --theme campbell`.
