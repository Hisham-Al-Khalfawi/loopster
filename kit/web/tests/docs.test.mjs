// Docs viewer (OWNER-UX § 6g, 4.6 S004): kit/web/docs.js pure helpers: the safe Markdown parser (every form the
// docs use: headings with anchors, paragraphs, lists, tables, code blocks, block quotes, links, images, rules),
// raw HTML kept as text, links sorted into page / anchor / external and anything else refused (javascript:),
// images only from the installed docs, search across pages, deep links in the address, and the OS switch.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const D = require("../docs.js");

test("headings get GitHub-style anchors, repeated ones a -1 suffix", () => {
  const b = D.parse("# Web dashboard\n\n## Start it\n\n## Start it\n\n### `LOOPSTER_SANDBOX` (4.0)\n");
  assert.deepEqual(b.map((x) => [x.t, x.level, x.id]), [["h", 1, "web-dashboard"], ["h", 2, "start-it"], ["h", 2, "start-it-1"], ["h", 3, "loopster_sandbox-40"]]);
  assert.equal(D.slug("Diagnose steps, deferral and the owner queue"), "diagnose-steps-deferral-and-the-owner-queue");
  assert.equal(D.slug("**Bold** and [link](x.md)"), "bold-and-link");
});

test("paragraphs join their lines; a blank line or a rule ends them", () => {
  const b = D.parse("one\ntwo\n\nthree\n\n---\n\nfour");
  assert.deepEqual(b.map((x) => x.t), ["p", "p", "hr", "p"]);
  assert.equal(b[0].text, "one\ntwo");
});

test("fenced code keeps its text and language, markup inside is not parsed", () => {
  const b = D.parse("```bash\n./setup.sh   # **not bold**\n<script>x</script>\n```\n\n```\nplain\n```");
  assert.deepEqual(b[0], { t: "code", lang: "bash", text: "./setup.sh   # **not bold**\n<script>x</script>" });
  assert.equal(b[1].lang, "");
  assert.equal(b[1].text, "plain");
  const indented = D.parse("1. step\n\n   ```text\n   out\n   ```\n");
  assert.equal(indented[0].items[0].blocks[1].t, "code");
  assert.equal(indented[0].items[0].blocks[1].text, "out");
});

test("lists: bullets, numbered with their start, nested by indentation, items with several lines", () => {
  const b = D.parse("- a\n- b\n  - b1\n  - b2\n- c\n  more c\n\n3. x\n4. y\n");
  assert.equal(b[0].t, "list");
  assert.equal(b[0].ordered, false);
  assert.equal(b[0].items.length, 3);
  assert.equal(b[0].items[1].blocks[1].t, "list");
  assert.equal(b[0].items[1].blocks[1].items.length, 2);
  assert.equal(b[0].items[2].blocks[0].text, "c\nmore c");
  assert.equal(b[1].ordered, true);
  assert.equal(b[1].start, 3);
});

test("tables: header, alignment, rows; pipes inside code stay in the cell", () => {
  const b = D.parse("| Key | Default |\n|:---|---:|\n| `a|b` | 1 |\n| c | 2 |\n");
  assert.equal(b[0].t, "table");
  assert.deepEqual(b[0].head, ["Key", "Default"]);
  assert.deepEqual(b[0].align, ["left", "right"]);
  assert.deepEqual(b[0].rows, [["`a|b`", "1"], ["c", "2"]]);
});

test("block quotes hold blocks", () => {
  const b = D.parse("> **You:** Add CSV export.\n>\n> Second.\n");
  assert.equal(b[0].t, "quote");
  assert.deepEqual(b[0].blocks.map((x) => x.t), ["p", "p"]);
});

test("raw HTML is never markup: it stays text in a paragraph", () => {
  const b = D.parse("<div onclick=\"x()\">hi</div>\n<img src=x onerror=alert(1)>");
  assert.equal(b[0].t, "p");
  const n = D.inline(b[0].text);
  assert.deepEqual(n.map((x) => x.t), ["text"]);
  assert.match(n[0].v, /<div onclick/);
});

test("inline: code, bold, italics, links, images; code wins over everything inside it", () => {
  const n = D.inline("Run `a **b**` then **bold _em_** and *it* [Install](install.md#windows) ![Shot](images/web-tree.png)");
  assert.deepEqual(n.map((x) => x.t), ["text", "code", "text", "strong", "text", "em", "text", "link", "text", "img"]);
  assert.equal(n[1].v, "a **b**");
  assert.deepEqual(n[3].c.map((x) => x.t), ["text", "em"]);
  assert.equal(n[7].href, "install.md#windows");
  assert.equal(n[7].c[0].v, "Install");
  assert.deepEqual(n[9], { t: "img", src: "images/web-tree.png", alt: "Shot" });
  assert.deepEqual(D.inline("snake_case_name and 2*3*4").map((x) => x.t), ["text"]);
  const bad = D.inline("a [x](javascript:alert(1)) b");
  assert.deepEqual(bad.map((x) => x.t), ["text", "link", "text"]);
  assert.equal(bad[1].href, "javascript:alert(1)");
  assert.equal(bad[2].v, " b");
});

test("links: pages and anchors stay in the viewer, http(s) opens outside, anything else is refused", () => {
  assert.deepEqual(D.link("install.md#windows"), { kind: "page", page: "install", anchor: "windows" });
  assert.deepEqual(D.link("./concepts.md"), { kind: "page", page: "concepts", anchor: "" });
  assert.deepEqual(D.link("#linux"), { kind: "anchor", anchor: "linux" });
  assert.deepEqual(D.link("https://example.org/a?b"), { kind: "external", url: "https://example.org/a?b" });
  for (const bad of ["javascript:alert(1)", " JavaScript:alert(1)", "java\tscript:alert(1)", "data:text/html,x",
    "vbscript:x", "//evil.example/x", "../README.md", "images/../../x.md", "file:///etc/passwd", "mailto:a@b"]) {
    assert.equal(D.link(bad), null, bad);
  }
});

test("images: only the installed docs images, through /docs/images/", () => {
  assert.equal(D.imageSrc("images/web-tree.png"), "/docs/images/web-tree.png");
  assert.equal(D.imageSrc("./images/windows/win-dashboard.png"), "/docs/images/windows/win-dashboard.png");
  for (const bad of ["https://example.org/x.png", "images/../secret.png", "javascript:x", "/etc/x.png", "data:image/png;base64,AA"]) {
    assert.equal(D.imageSrc(bad), null, bad);
  }
});

test("search finds every word in a section, case-insensitive, with the section's anchor", () => {
  const pages = [
    { page: "install", title: "Install", text: "# Install\n\nIntro.\n\n## Windows\n\nUse winget and PowerShell.\n" },
    { page: "concepts", title: "Concepts", text: "# Concepts\n\n## Steps\n\nOne step, one session.\n" },
  ];
  const r = D.search(pages, "WINGET powershell");
  assert.equal(r.length, 1);
  assert.deepEqual([r[0].page, r[0].anchor, r[0].heading], ["install", "windows", "Windows"]);
  assert.match(r[0].snippet, /winget/);
  assert.deepEqual(D.search(pages, "  "), []);
  assert.equal(D.search(pages, "session").length, 1);
});

test("deep links: #docs/<page>#<anchor> among the page's other hash items", () => {
  assert.deepEqual(D.fromHash("#docs/install#windows"), { page: "install", anchor: "windows" });
  assert.deepEqual(D.fromHash("#pins=a,b&docs/concepts"), { page: "concepts", anchor: "" });
  assert.equal(D.fromHash("#pins=a"), null);
  assert.equal(D.fromHash("#docs/../x"), null);
  assert.equal(D.withDocs("#pins=a", "install", "linux"), "#pins=a&docs/install#linux");
  assert.equal(D.withDocs("#pins=a&docs/x#y", null), "#pins=a");
  assert.equal(D.withDocs("", "readme", ""), "#docs/readme");
});

test("OS switch: the matching command block (with its label) comes first in each pair", () => {
  const b = D.parse("Intro.\n\n**Linux / macOS**\n\n```bash\n./setup.sh\n```\n\n**Windows (PowerShell 7)**\n\n```powershell\n./setup.ps1\n```\n\nAfter.");
  const win = D.forOs(b, "windows");
  assert.deepEqual(win.map((x) => x.lang || x.text), ["Intro.", "**Windows (PowerShell 7)**", "powershell", "**Linux / macOS**", "bash", "After."]);
  assert.deepEqual(D.forOs(b, "unix"), b);
  const lone = D.parse("```bash\nls\n```");
  assert.deepEqual(D.forOs(lone, "windows"), lone);
});

test("the page list and table of contents come from the headings", () => {
  const b = D.parse("# Title\n\n## One\n\n### One a\n\n#### deep\n\n## Two\n");
  assert.deepEqual(D.toc(b).map((x) => [x.level, x.id]), [[2, "one"], [3, "one-a"], [2, "two"]]);
  assert.equal(D.title(b), "Title");
});
