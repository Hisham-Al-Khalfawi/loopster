// Screenshots for docs/images/ (PUBLISH § 4.1) from the demo platforms.
// Needs Playwright (found through NODE_PATH; the script exits 0 with a note when it is missing).
// Usage: node tools/screenshots/shots.mjs --demo <demo dir> --out docs/images [--term <dir with *.html>]
//          [--brand <dir with lobster.png and wordmark.png>] [--only a,b] [--python <interpreter>]
//          [--termmap src:name,…]  (terminal pages <src>.html shot as <name>.png; default the Linux four)
//   The demo comes from `python3 -B tools/demo/make_demo.py --out <demo dir>`, with the stand-in runner
//   (`python3 -B kit/demo/make_demo.py run --loop <demo dir>/acme-shop/loop --interval 3600`) holding S014.
//   Terminal pages come from tools/screenshots/ansi2html.py (see tools/screenshots/README.md).
// The web server runs on port 8799 with a temporary state dir; its token is read from its stdout at run
// time and never written anywhere. Emoji need a colour emoji font: point FONTCONFIG_FILE at a fonts.conf
// that adds one (README).
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) {
  console.log("shots: playwright not found (set NODE_PATH to a node_modules with playwright); skipped");
  process.exit(0);
}
const args = {}; for (let i = 2; i < process.argv.length; i += 2) args[process.argv[i].replace(/^--/, "")] = process.argv[i + 1];
const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const DEMO = path.resolve(args.demo || ""), OUT = path.resolve(args.out || path.join(REPO, "docs", "images"));
const ONLY = args.only ? new Set(args.only.split(",")) : null;
const PORT = Number(args.port || 8799);
const PY = args.python || "python3";
const want = (n) => !ONLY || ONLY.has(n);
fs.mkdirSync(OUT, { recursive: true });

function startServer(readOnly) {
  const state = fs.mkdtempSync(path.join(os.tmpdir(), "loopweb-state-"));
  const a = ["-B", path.join(REPO, "kit", "web", "loop_web.py"), "--port", String(PORT),
    "--root", path.join(DEMO, "acme-shop"), "--root", path.join(DEMO, "acme-api")];
  if (readOnly) a.push("--read-only");
  const p = spawn(PY, a, { env: { ...process.env, LOOP_WEB_STATE: state, LOOP_TZ: "UTC" }, stdio: ["ignore", "pipe", "pipe"] });
  return new Promise((res, rej) => {
    let buf = "";
    const t = setTimeout(() => rej(new Error("server did not start: " + buf.replace(/token=\S+/g, "token=…"))), 20000);
    p.stdout.on("data", (d) => {
      buf += d;
      if (/loop web:/.test(buf)) {
        clearTimeout(t);
        const m = /#token=(\S+)/.exec(buf);
        res({ proc: p, token: m ? m[1] : "", state });
      }
    });
    p.stderr.on("data", (d) => { buf += d; });
  });
}
async function stop(s) { s.proc.kill("SIGTERM"); await new Promise((r) => s.proc.on("exit", r)); fs.rmSync(s.state, { recursive: true, force: true }); }

const BASE = `http://127.0.0.1:${PORT}/`;
async function page(browser, opt = {}) {
  const ctx = await browser.newContext({ viewport: opt.viewport || { width: 1440, height: 900 },
    deviceScaleFactor: opt.scale || 1, colorScheme: opt.dark ? "dark" : "light", timezoneId: "UTC" });
  const pg = await ctx.newPage();
  await pg.goto(BASE + (opt.hash || ""));
  await pg.waitForSelector("#platform option", { state: "attached", timeout: 20000 });
  const v = await pg.evaluate((name) => {
    const o = [...document.querySelectorAll("#platform option")].find((x) => x.textContent.includes(name));
    return o ? o.value : null;
  }, opt.project || "acme-shop");
  if (v !== null) await pg.selectOption("#platform", v);
  await pg.waitForSelector("#tree tr", { timeout: 20000 });
  await pg.waitForTimeout(2000);
  return pg;
}
async function element(pg, sel, file) {
  const loc = pg.locator(sel).first();
  await loc.scrollIntoViewIfNeeded();
  const b = await loc.boundingBox();
  const vp = pg.viewportSize();
  const doc = await pg.evaluate(() => ({ w: document.documentElement.scrollWidth, h: document.documentElement.scrollHeight }));
  const x = Math.max(0, b.x - 16), y = Math.max(0, b.y - 16);
  await pg.screenshot({ path: file, clip: { x, y, width: Math.min(b.width + 32, vp.width - x), height: b.height + 32 } });
}
const shot = (n) => path.join(OUT, n + ".png");

const browser = await chromium.launch();
let s = await startServer(false);
try {
  if (want("web-overview-light")) { const pg = await page(browser); await pg.screenshot({ path: shot("web-overview-light") }); await pg.context().close(); }
  if (want("web-overview-dark")) { const pg = await page(browser, { dark: true }); await pg.screenshot({ path: shot("web-overview-dark") }); await pg.context().close(); }
  if (want("web-progress-graph")) { const pg = await page(browser); await element(pg, "#charts .pg", shot("web-progress-graph")); await pg.context().close(); }
  if (want("web-charts")) {
    const pg = await page(browser, { viewport: { width: 1440, height: 1100 } });
    await pg.evaluate(() => window.scrollTo(0, (document.querySelector("#charts .chart-grid") || document.getElementById("charts")).getBoundingClientRect().top + window.scrollY - 56));
    await pg.waitForTimeout(500); await pg.screenshot({ path: shot("web-charts") }); await pg.context().close();
  }
  if (want("web-tree")) {
    const pg = await page(browser);
    for (const t of ["T2 — Payments", "T3 — Checkout flow"]) { await pg.locator("#tree tr", { hasText: t }).first().locator("button.tog").click(); await pg.waitForTimeout(400); }
    await pg.evaluate(() => window.scrollTo(0, document.getElementById("tree").getBoundingClientRect().top + window.scrollY - 56));
    await pg.waitForTimeout(1200); await pg.screenshot({ path: shot("web-tree") }); await pg.context().close();
  }
  if (want("web-step-details")) {
    const pg = await page(browser);
    await pg.locator("main a, main button", { hasText: new RegExp("^" + (args.step || "S007") + "$") }).first().click();
    await pg.waitForTimeout(1500);
    await element(pg, "#stepinfo", shot("web-step-details")); await pg.context().close();
  }
  if (want("web-timeline")) {
    const pg = await page(browser, { viewport: { width: 1440, height: 700 } });
    await pg.evaluate(() => window.scrollTo(0, document.getElementById("timeline").getBoundingClientRect().top + window.scrollY - 56));
    await pg.waitForTimeout(800); await pg.screenshot({ path: shot("web-timeline") }); await pg.context().close();
  }
  if (want("web-activity")) { const pg = await page(browser); await element(pg, "#activity", shot("web-activity")); await pg.context().close(); }
  if (want("web-lock")) {
    const pg = await page(browser);
    await pg.click("#lock-btn"); await pg.fill("#lock-input", "x".repeat(24));
    await element(pg, "#lock", shot("web-lock")); await pg.context().close();
  }
  if (want("web-drawer")) {
    const pg = await page(browser, { hash: "#token=" + s.token });
    await pg.waitForTimeout(800);
    if (!(await pg.locator("#ctl-drawer.open, body.drawer-open").count())) await pg.click("#ctl-open").catch(() => {});
    await pg.waitForTimeout(800); await pg.screenshot({ path: shot("web-drawer") }); await pg.context().close();
  }
  if (want("web-drawer-mobile")) {
    const pg = await page(browser, { viewport: { width: 375, height: 812 }, scale: 2, hash: "#token=" + s.token });
    await pg.waitForTimeout(800);
    if (!(await pg.locator("#ctl-drawer.open, body.drawer-open").count())) await pg.click("#ctl-open").catch(() => {});
    await pg.waitForTimeout(800); await pg.screenshot({ path: shot("web-drawer-mobile") }); await pg.context().close();
  }
  if (want("web-read-only")) {
    await stop(s); s = await startServer(true);
    const pg = await page(browser, { dark: true });
    await pg.click("#ctl-open").catch(() => {});
    await pg.waitForTimeout(800); await pg.screenshot({ path: shot("web-read-only") }); await pg.context().close();
  }
  if (args.term) {
    const map = args.termmap ? args.termmap.split(",").map((x) => x.split(":"))
      : [["dash", "term-dashboard"], ["status", "term-status"], ["steps", "term-steps"], ["controls", "term-controls"]];
    for (const [src, name] of map) {
      const f = path.join(path.resolve(args.term), src + ".html");
      if (!want(name) || !fs.existsSync(f)) continue;
      const ctx = await browser.newContext({ viewport: { width: 1000, height: 400 } });
      const pg = await ctx.newPage(); await pg.goto(pathToFileURL(f).href);
      await pg.screenshot({ path: shot(name), fullPage: true }); await ctx.close();
    }
  }
  if (args.brand && want("social-preview")) {
    // Social preview (1280×640): logo + wordmark from --brand <dir> (lobster.png, wordmark.png) over a crop of
    // the light overview, which must exist in --out already.
    const img = (f) => "data:image/png;base64," + fs.readFileSync(f).toString("base64");
    const html = `<!doctype html><meta charset=utf-8><style>
      html,body{margin:0;width:1280px;height:640px;overflow:hidden;background:#fff;font-family:'DejaVu Sans',sans-serif}
      .head{display:flex;align-items:center;gap:26px;padding:44px 64px 0}
      .head .logo{width:150px;height:150px}.head .word{height:92px}
      .tag{color:#3d4752;font-size:27px;padding:10px 64px 0 68px}
      .shot{position:absolute;left:64px;top:300px;width:1152px;height:380px;border-radius:12px;overflow:hidden;
        box-shadow:0 8px 32px rgba(0,0,0,.18);border:1px solid #d0d7de;background:url(${img(path.join(OUT, "web-overview-light.png"))}) 0 0/1152px auto no-repeat}
      </style><div class=head><img class=logo src="${img(path.join(path.resolve(args.brand), "lobster.png"))}">
      <img class=word src="${img(path.join(path.resolve(args.brand), "wordmark.png"))}"></div>
      <div class=tag>Long coding jobs as small verified steps, one fresh Claude Code session each</div><div class=shot></div>`;
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 640 } });
    const pg = await ctx.newPage(); await pg.setContent(html); await pg.waitForTimeout(300);
    await pg.screenshot({ path: shot("social-preview") }); await ctx.close();
  }
} finally {
  await stop(s).catch(() => {});
  await browser.close();
}
for (const f of fs.readdirSync(OUT).filter((f) => f.endsWith(".png")).sort()) console.log("shots:", f, fs.statSync(path.join(OUT, f)).size);
