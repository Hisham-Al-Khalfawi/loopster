// Screenshots for docs/images/ (PUBLISH § 4.1) from the demo platforms.
// Needs Playwright (found through NODE_PATH; the script exits 0 with a note when it is missing).
// Usage: node tools/screenshots/shots.mjs --demo <demo dir> --out docs/images [--term <dir with *.html>]
//          [--brand <dir with lobster.png and wordmark.png>] [--only a,b] [--python <interpreter>]
//          [--termmap src:name,…]  (terminal pages <src>.html shot as <name>.png; default every term-*/cli-* page)
//          [--kit <demo dir>/.kit]  (the server and kit home of a demo built with --version: the page shows that version)
//   Feature images (PUBLISH § 4.4 part 1, --only web-tokens,…): web-tokens, web-scoped, web-depmap, web-problems,
//   web-gate, web-owner-action, web-warnings, web-overview-page. web-scoped creates a scoped token through the API
//   with the write token and uses its secret in the page only.
//   Part 2 (--only web-settings,…): web-settings, web-logo, web-tip, web-docs, web-live, web-how-it-went, web-alerts,
//   web-notifications, web-schedule, web-sessions, and with [--editor <demo built --state editor>] web-editor,
//   with [--hub <demo built --state hub>] web-hub.
//   The demo comes from `python3 -B tools/demo/make_demo.py --out <demo dir>`, with the stand-in runner
//   (`python3 -B kit/demo/make_demo.py run --loop <demo dir>/acme-shop/loopster --interval 3600`) holding S014.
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
const KIT = args.kit ? path.resolve(args.kit) : path.join(REPO, "kit");
const want = (n) => !ONLY || ONLY.has(n);
fs.mkdirSync(OUT, { recursive: true });

function startServer(readOnly, demo = DEMO, hub = false) {
  const state = fs.mkdtempSync(path.join(os.tmpdir(), "loopweb-state-"));
  const a = ["-B", path.join(KIT, "web", "server.py"), "--port", String(PORT),
    "--root", path.join(demo, "acme-shop"), "--root", path.join(demo, "acme-api")];
  if (readOnly) a.push("--read-only");
  if (hub) a.push("--hub", path.join(demo, "hub", "hosts.conf"));
  // a worker session's own LOOP_* variables never reach the demo server
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^LOOP(STER)?_/.test(k)));
  Object.assign(env, { LOOPSTER_WEB_STATE: state, LOOPSTER_TZ: "UTC" });
  if (hub) env.LOOPSTER_HUB_SSH = path.join(demo, "hub", "fake-ssh.py");
  if (args.kit) Object.assign(env, { LOOPSTER_HOME: KIT, CLAUDE_CONFIG_DIR: fs.mkdtempSync(path.join(os.tmpdir(), "loopweb-cc-")) });
  const p = spawn(PY, a, { env, stdio: ["ignore", "pipe", "pipe"] });
  return new Promise((res, rej) => {
    let buf = "";
    const t = setTimeout(() => rej(new Error("server did not start: " + buf.replace(/token=\S+/g, "token=…"))), 20000);
    p.stdout.on("data", (d) => {
      buf += d;
      if (/loopster web:/.test(buf)) {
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
  await pg.evaluate((name) => { // the select is hidden behind the project button: set it and send change
    const s = document.getElementById("platform"), o = [...s.options].find((x) => x.textContent.includes(name));
    if (o && s.value !== o.value) { s.value = o.value; s.dispatchEvent(new Event("change", { bubbles: true })); }
  }, opt.project || "acme-shop");
  await pg.waitForSelector("#tree tr", { state: "attached", timeout: 20000 });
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
async function section(pg, sec) { // a left-panel section opens in its dialog
  await pg.locator(`#left-panel [data-sec="${sec}"]`).first().click();
  await pg.waitForSelector("dialog[open]", { timeout: 10000 }); await pg.waitForTimeout(1200);
}
async function closeDrawer(pg) {
  if (await pg.locator("#ctl-drawer.open, body.drawer-open").count()) await pg.click("#ctl-close").catch(() => {});
  await pg.waitForTimeout(500);
}
async function stack(parts, name, gap) { // part images one under the other (gap: a dotted line for the cut)
  const ctx = await browser.newContext({ viewport: { width: 1000, height: 400 } }), p2 = await ctx.newPage();
  const img = (n) => "data:image/png;base64," + fs.readFileSync(shot(n)).toString("base64");
  const sep = gap ? '<div style="margin:6px 24px;border-top:2px dashed #b8c0c8"></div>' : '<div style="height:8px"></div>';
  await p2.setContent('<body style="margin:0;background:#fff">' + parts.map((n) => `<img src="${img(n)}" style="display:block;margin:0 8px">`).join(sep) + "</body>");
  await p2.waitForTimeout(300);
  const wh = await p2.evaluate(() => ({ w: Math.max(...[...document.images].map((i) => i.naturalWidth + 16)), h: document.body.scrollHeight }));
  await p2.setViewportSize({ width: wh.w, height: wh.h }); await p2.screenshot({ path: shot(name) }); await ctx.close();
  for (const n of parts) fs.rmSync(shot(n));
}
async function apiPost(token, route, body) {
  const r = await fetch(BASE + route.replace(/^\//, ""), { method: "POST", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", "X-Loop-Token": token, "Origin": BASE.replace(/\/$/, "") } });
  return r.json();
}

if (args.kit) fs.rmSync(path.join(KIT, "tokens.json"), { force: true }); // the demo kit copy: scoped tokens of an earlier run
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
    const pg = await page(browser); await section(pg, "steps"); // the tree opens in the Steps section's dialog
    for (const t of ["T2 — Payments", "T3 — Checkout flow"]) { await pg.locator("#tree tr", { hasText: t }).first().locator("button.tog").click(); await pg.waitForTimeout(400); }
    await pg.waitForTimeout(1200); await pg.screenshot({ path: shot("web-tree") }); await pg.context().close();
  }
  if (want("web-step-details")) {
    const pg = await page(browser, { viewport: { width: 1440, height: 1300 } }); await section(pg, "steps");
    await pg.locator("#tree tr", { hasText: args.steptopic || "T2 — Payments" }).first().locator("button.tog").click(); await pg.waitForTimeout(400);
    await pg.locator("#tree a, #tree button", { hasText: new RegExp("^" + (args.step || "S007") + "$") }).first().click();
    await pg.waitForTimeout(1500); // the step opens in its own dialog
    await element(pg, "dialog[open]", shot("web-step-details")); await pg.context().close();
  }
  if (want("web-timeline")) {
    const pg = await page(browser, { viewport: { width: 1440, height: 700 } });
    await pg.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await pg.waitForTimeout(1500); // lazy cards draw first
    await pg.evaluate(() => window.scrollTo(0, (document.querySelector(".tl-color") || document.getElementById("timeline")).getBoundingClientRect().top + window.scrollY - 70));
    await pg.waitForTimeout(800); await pg.screenshot({ path: shot("web-timeline") }); await pg.context().close();
  }
  if (want("web-tree-providers")) { // § 23: the provider badges, around the step that ran on another agent (demo S012)
    const pg = await page(browser, { viewport: { width: 1440, height: 640 } }); await section(pg, "steps");
    for (const t of ["T2 — Payments", "T3 — Checkout flow"]) { await pg.locator("#tree tr", { hasText: t }).first().locator("button.tog").click(); await pg.waitForTimeout(400); }
    const row = pg.locator("#tree tr", { hasText: args.provstep || "S012" }).first(); await row.scrollIntoViewIfNeeded(); await pg.waitForTimeout(1000);
    await element(pg, "dialog[open]", shot("web-tree-providers")); await pg.context().close();
  }
  if (want("web-timeline-providers")) { // § 23.4: the Timeline coloured by provider (deep link tcolor=provider)
    const pg = await page(browser, { viewport: { width: 1440, height: 700 }, hash: "#tcolor=provider" });
    await pg.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await pg.waitForTimeout(1500); // lazy cards draw first
    await pg.evaluate(() => window.scrollTo(0, (document.querySelector(".tl-color") || document.getElementById("timeline")).getBoundingClientRect().top + window.scrollY - 70));
    await pg.waitForTimeout(800); await pg.screenshot({ path: shot("web-timeline-providers") }); await pg.context().close();
  }
  if (want("web-agent-mix")) { // the agent mix: the Providers card (Claude and the other agent's steps)
    const pg = await page(browser); await element(pg, "figure.lc-card:has(.lc-title:text-is('Providers'))", shot("web-agent-mix")); await pg.context().close();
  }
  if (want("web-activity")) { const pg = await page(browser); // the card is drawn once it scrolls into view
    await pg.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await pg.waitForTimeout(1500); await element(pg, "figure.lc-card:has(.lc-title:text-is('Steps done by hour and day'))", shot("web-activity")); await pg.context().close(); }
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
  // ---- feature images (PUBLISH § 4.4, part 1) ----
  if (want("web-problems")) {
    const pg = await page(browser, { hash: "#token=" + s.token }); await closeDrawer(pg);
    await section(pg, "problems"); await pg.screenshot({ path: shot("web-problems") }); await pg.context().close();
  }
  if (want("web-owner-action")) {
    const pg = await page(browser, { hash: "#token=" + s.token }); await closeDrawer(pg);
    const bb = await pg.locator("#pb-banner").boundingBox();
    await pg.screenshot({ path: shot("web-owner-action-banner"), clip: { x: bb.x - 8, y: bb.y - 8, width: bb.width + 16, height: bb.height + 16 } });
    await section(pg, "problems");
    const card = pg.locator("#card-dlg .pb-card, #card-dlg article, #card-dlg li", { hasText: "Shipping options" }).filter({ hasText: "Retry now" }).last();
    await card.scrollIntoViewIfNeeded(); const b = await card.boundingBox();
    await pg.screenshot({ path: shot("web-owner-action-card"), clip: { x: b.x - 8, y: b.y - 8, width: b.width + 16, height: b.height + 16 } });
    await pg.context().close();
    await stack(["web-owner-action-banner", "web-owner-action-card"], "web-owner-action", false); // the banner above the card
  }
  if (want("web-gate")) {
    const pg = await page(browser, { hash: "#token=" + s.token });
    if (!(await pg.locator("#ctl-drawer.open, body.drawer-open").count())) await pg.click("#ctl-open").catch(() => {});
    await pg.waitForTimeout(800);
    await element(pg, "#ctl-drawer details:has(.gate-card), #ctl-drawer [data-panel=questions], #ctl-drawer details:has-text('Questions (')", shot("web-gate"));
    await pg.context().close();
  }
  if (want("web-depmap")) {
    const pg = await page(browser, { hash: "#token=" + s.token }); await closeDrawer(pg);
    await section(pg, "deps");
    await pg.locator("dialog[open] button", { hasText: /^Project$/ }).first().click(); await pg.waitForTimeout(1200);
    await pg.locator("dialog[open] label", { hasText: "Hide done" }).first().click(); await pg.waitForTimeout(1200);
    await pg.locator("dialog[open] button", { hasText: /^Fit$/ }).first().click().catch(() => {}); await pg.waitForTimeout(1200);
    await pg.screenshot({ path: shot("web-depmap") }); await pg.context().close();
  }
  if (want("web-warnings")) {
    const pg = await page(browser, { hash: "#token=" + s.token }); await closeDrawer(pg);
    await section(pg, "warnings"); await element(pg, "#card-dlg", shot("web-warnings")); await pg.context().close();
  }
  if (want("web-tokens") || want("web-scoped")) {
    // two scoped tokens for the table; the second one unlocks the scoped page
    await apiPost(s.token, "/api/tokens", { action: "create", label: "ci-viewer", preset: "viewer", platforms: "*", expires_days: 30 });
    // a few runner controls and no settings: the page greys out the rest with the reason
    const op = await apiPost(s.token, "/api/tokens", { action: "create", label: "night-operator", platforms: "*", expires_days: 7,
      perms: ["view.work", "view.live", "runner.pause", "runner.resume", "runner.stop", "request.retry-now"] });
    if (!op.secret) console.log("shots: token not created:", op.error || JSON.stringify(Object.keys(op)));
    if (want("web-tokens")) {
      const pg = await page(browser, { hash: "#token=" + s.token }); await closeDrawer(pg);
      await pg.evaluate(() => { location.hash = "#settings=access"; }); await pg.waitForTimeout(1500);
      // open state is stored on toggle; the panel redraws when the token list arrives, so set it twice
      for (let i = 0; i < 2; i++) {
        await pg.evaluate(() => { const d = document.querySelector("#settings-dlg #ctl-p-tokens"); if (d) d.open = true;
          const w = document.querySelector("#settings-dlg #ctl-p-token"); if (w) w.open = false; });
        await pg.waitForTimeout(1200);
      }
      // the panel is about 4000 px tall: its top (form, presets, first permissions) above its token table
      const panel = pg.locator("#settings-dlg #ctl-p-tokens"), table = panel.locator("table").last();
      await panel.evaluate((e) => e.scrollIntoView({ block: "start" })); await pg.waitForTimeout(400);
      const t = await panel.boundingBox();
      await pg.screenshot({ path: shot("web-tokens-top"), clip: { x: t.x - 8, y: t.y - 8, width: t.width + 16, height: 620 } });
      await table.evaluate((e) => e.scrollIntoView({ block: "center" })); await pg.waitForTimeout(400);
      const tb = await table.boundingBox();
      await pg.screenshot({ path: shot("web-tokens-table"), clip: { x: t.x - 8, y: tb.y - 40, width: t.width + 16, height: tb.height + 56 } });
      await pg.context().close();
      await stack(["web-tokens-top", "web-tokens-table"], "web-tokens", true);
    }
    if (want("web-scoped") && op.secret) {
      const pg = await page(browser, { hash: "#token=" + op.secret });
      if (!(await pg.locator("#ctl-drawer.open, body.drawer-open").count())) await pg.click("#ctl-open").catch(() => {});
      await pg.waitForTimeout(1500); await pg.screenshot({ path: shot("web-scoped") }); await pg.context().close();
    }
  }
  if (want("web-overview-page")) {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, timezoneId: "UTC" });
    const pg = await ctx.newPage(); await pg.goto(BASE + "overview"); await pg.waitForTimeout(4000);
    await pg.screenshot({ path: shot("web-overview-page") }); await ctx.close();
  }
  // ---- feature images (PUBLISH § 4.4, part 2) ----
  const tok = "#token=" + s.token;
  async function settingsShot(tab, name, sel, q) {
    const pg = await page(browser, { hash: tok }); await closeDrawer(pg);
    await pg.evaluate(([t, w]) => { location.hash = "#settings=" + t + (w ? "&q=" + encodeURIComponent(w) : ""); }, [tab, q]);
    await pg.waitForTimeout(1800);
    if (sel) {
      await pg.evaluate((x) => { const d = document.querySelector(x); if (d) d.open = true; }, sel); await pg.waitForTimeout(800);
      await element(pg, sel, shot(name));
    } else await element(pg, "#settings-dlg", shot(name));
    await pg.context().close();
  }
  if (want("web-settings")) await settingsShot("display", "web-settings", null, "colour");
  if (want("web-logo")) await settingsShot("logo", "web-logo", null);
  if (want("web-alerts")) await settingsShot("notifications", "web-alerts", "#settings-dlg #ctl-p-alerts");
  if (want("web-notifications")) await settingsShot("notifications", "web-notifications", "#settings-dlg #ctl-p-notify");
  if (want("web-tip")) {
    const pg = await page(browser, { hash: tok }); await closeDrawer(pg);
    await pg.locator("#charts .tip-btn, .tip-btn").first().click(); await pg.waitForTimeout(600);
    await pg.locator("#tip-pop .tip-more").first().click().catch(() => {}); await pg.waitForTimeout(600);
    const b = await pg.locator("#tip-pop").boundingBox();
    const x = Math.max(0, b.x - 120), y = Math.max(0, b.y - 60);
    await pg.screenshot({ path: shot("web-tip"), clip: { x, y, width: Math.min(b.width + 240, 1440 - x), height: Math.min(b.height + 100, 900 - y) } });
    await pg.context().close();
  }
  if (want("web-docs")) {
    const pg = await page(browser, { hash: tok + "&docs/web-dashboard" }); await pg.waitForTimeout(1500);
    await pg.locator("#docs-q").fill("token"); await pg.waitForTimeout(1200);
    await pg.screenshot({ path: shot("web-docs") }); await pg.context().close();
  }
  if (want("web-live")) {
    const pg = await page(browser, { hash: tok + "&live" }); await pg.waitForTimeout(3000);
    await pg.screenshot({ path: shot("web-live") }); await pg.context().close();
  }
  if (want("web-how-it-went")) {
    const pg = await page(browser, { hash: tok }); await closeDrawer(pg); // S007: late, retried, model upgraded
    await section(pg, "finished");
    await pg.evaluate(() => { const b = document.querySelector('button.how-open[aria-label^="How S007 went"]'); if (b) b.click(); });
    await pg.waitForTimeout(2000); await element(pg, "dialog[open]", shot("web-how-it-went")); await pg.context().close();
  }
  if (want("web-schedule")) {
    const pg = await page(browser, { hash: tok });
    if (!(await pg.locator("#ctl-drawer.open, body.drawer-open").count())) await pg.click("#ctl-open").catch(() => {});
    await pg.waitForTimeout(800);
    await pg.evaluate(() => { const d = document.getElementById("ctl-p-schedule"); if (d) { d.open = true; d.scrollIntoView(); } });
    await pg.waitForTimeout(800); await pg.click("#sch-pause"); await pg.waitForTimeout(800);
    await pg.locator("#ctl-dialog select").first().selectOption("step").catch(() => {}); await pg.waitForTimeout(600);
    await element(pg, "#ctl-dialog", shot("web-schedule")); await pg.context().close();
  }
  if (want("web-sessions")) {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, timezoneId: "UTC" });
    const pg = await ctx.newPage(); await pg.goto(BASE + "sessions" + tok); await pg.waitForTimeout(4000);
    await pg.screenshot({ path: shot("web-sessions") }); await ctx.close();
  }
  if (want("web-editor") && args.editor) { // the `editor` demo state: a saved draft with a lint error and a warning
    await stop(s); s = await startServer(false, path.resolve(args.editor));
    const pg = await page(browser, { hash: "#token=" + s.token });
    if (!(await pg.locator("#ctl-drawer.open, body.drawer-open").count())) await pg.click("#ctl-open").catch(() => {});
    await pg.waitForTimeout(800);
    await pg.evaluate(() => document.querySelector('button[aria-label="Write a new phase in the program editor"]').click());
    await pg.waitForTimeout(2000);
    const ds = pg.locator('#editor select[aria-label="Open a draft"]');
    const v = await ds.evaluate((e) => (e.options[1] || {}).value || ""); if (v) await ds.selectOption(v);
    await pg.waitForTimeout(2000); await pg.screenshot({ path: shot("web-editor") }); await pg.context().close();
  }
  if (want("web-hub") && args.hub) { // the `hub` demo state: two servers through the stand-in ssh
    await stop(s); s = await startServer(true, path.resolve(args.hub), true);
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, timezoneId: "UTC" });
    const pg = await ctx.newPage(); await pg.goto(BASE + "overview"); await pg.waitForTimeout(6000);
    await pg.screenshot({ path: shot("web-hub") }); await ctx.close();
  }
  if (want("web-read-only")) {
    await stop(s); s = await startServer(true);
    const pg = await page(browser, { dark: true });
    await pg.click("#ctl-open").catch(() => {});
    await pg.waitForTimeout(800); await pg.screenshot({ path: shot("web-read-only") }); await pg.context().close();
  }
  if (args.term) {
    // terms.sh names each page like its image (term-*.html, cli-*.html); --termmap maps other names (Windows)
    const map = args.termmap ? args.termmap.split(",").map((x) => x.split(":"))
      : fs.readdirSync(path.resolve(args.term)).filter((f) => /^(term|cli)-.*\.html$/.test(f)).sort()
        .map((f) => [f.slice(0, -5), f.slice(0, -5)]);
    for (const [src, name] of map) {
      const f = path.join(path.resolve(args.term), src + ".html");
      if (!want(name) || !fs.existsSync(f)) continue;
      const ctx = await browser.newContext({ viewport: { width: 1034, height: 120 } }); // the frame: 1000 px + margins; fullPage sets the height
      const pg = await ctx.newPage(); await pg.goto(pathToFileURL(f).href);
      const w = await pg.evaluate(() => document.documentElement.scrollWidth); // a page made wider with --cols
      if (w > 1034) await pg.setViewportSize({ width: w, height: 120 });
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
      <div class=tag>Plan, run and watch long coding work, one small checked step at a time, on Claude Code or other coding agents</div><div class=shot></div>`;
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 640 } });
    const pg = await ctx.newPage(); await pg.setContent(html); await pg.waitForTimeout(300);
    await pg.screenshot({ path: shot("social-preview") }); await ctx.close();
  }
} finally {
  await stop(s).catch(() => {});
  await browser.close();
}
for (const f of fs.readdirSync(OUT).filter((f) => f.endsWith(".png")).sort()) console.log("shots:", f, fs.statSync(path.join(OUT, f)).size);
