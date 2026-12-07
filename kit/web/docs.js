"use strict";
/* Docs in the dashboard (OWNER-UX § 6g, 4.6 S004). The 📖 Docs button opens a viewer inside the page for the
   Markdown pages setup installed into <kit home>/docs/ (served by loop_web.py: /api/docs, /api/docs/<page>,
   /docs/images/<file>; nothing is fetched from the internet).
   - A small safe Markdown parser and DOM renderer: headings with GitHub-style anchors, paragraphs, lists, tables,
     code blocks (with a copy button), block quotes, rules, links and images. No raw HTML is ever rendered: every
     node is made with createElement and textContent; an HTML tag in the text stays text.
   - Links: <page>.md[#anchor] and #anchor open inside the viewer, http(s) opens in a new tab (rel noopener),
     anything else (javascript:, data:, //host, ../) is refused and shown as plain text. Images only from
     images/ of the installed docs.
   - Navigation: page list, table of contents, search across every page (client side), back and forward inside
     the viewer, deep links #docs/<page>#<anchor> (beside the page's other hash items, see panel.js), and an OS
     switch that puts the Windows (PowerShell) or the Linux/macOS command block first. Theme and text size come
     from the View settings through the page's CSS variables.
   Plain script, no library; browser: window.LoopDocs, Node tests: module.exports (pure helpers only). */
(function (root, factory) {
  var api = factory(typeof document !== "undefined" ? document : null, typeof window !== "undefined" ? window : null);
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.LoopDocs = api;
})(typeof window !== "undefined" ? window : this, function (doc, win) {
  var PAGE_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/;

  // ---------- Markdown → blocks (pure) ----------
  var LIST_RE = /^( *)([-*+]|\d{1,9}[.)])( +|$)(.*)$/;
  var FENCE_RE = /^( {0,3})(`{3,}|~{3,})\s*([^`\s]*)[^`]*$/;
  var HEAD_RE = /^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$/;
  var HR_RE = /^ {0,3}([-*_])(?:\s*\1){2,}\s*$/;
  var QUOTE_RE = /^ {0,3}>/;
  var SEP_RE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

  function detab(l) { return l.replace(/^\t+/, function (t) { return new Array(t.length * 4 + 1).join(" "); }); }
  function indentOf(l) { return /^ */.exec(l)[0].length; }
  function strip(l, n) { var i = 0; while (i < n && l.charAt(i) === " ") i += 1; return l.slice(i); }
  function blank(l) { return /^\s*$/.test(l); }
  function startsBlock(l) { return FENCE_RE.test(l) || HEAD_RE.test(l) || HR_RE.test(l) || QUOTE_RE.test(l) || LIST_RE.test(l); }

  // Table cells: split on | outside code spans; \| is a literal pipe.
  function cells(line) {
    var s = line.trim(), out = [], cur = "", tick = 0, i = 0;
    if (s.charAt(0) === "|") s = s.slice(1);
    if (s.charAt(s.length - 1) === "|" && s.charAt(s.length - 2) !== "\\") s = s.slice(0, -1);
    while (i < s.length) {
      var c = s.charAt(i);
      if (c === "\\" && s.charAt(i + 1) === "|") { cur += tick ? "\\|" : "|"; i += 2; continue; }
      if (c === "`") { var n = /^`+/.exec(s.slice(i))[0].length; tick = tick === 0 ? n : (tick === n ? 0 : tick); cur += s.substr(i, n); i += n; continue; }
      if (c === "|" && !tick) { out.push(cur.trim()); cur = ""; i += 1; continue; }
      cur += c; i += 1;
    }
    out.push(cur.trim());
    return out;
  }
  function alignOf(c) { var l = c.charAt(0) === ":", r = c.charAt(c.length - 1) === ":"; return l && r ? "center" : r ? "right" : l ? "left" : ""; }

  function parseBlocks(lines, ids) {
    var out = [], i = 0, m;
    while (i < lines.length) {
      var l = lines[i];
      if (blank(l)) { i += 1; continue; }
      if ((m = FENCE_RE.exec(l))) {
        var ind = m[1].length, mark = m[2], body = [], close = new RegExp("^ {0,3}" + (mark.charAt(0) === "`" ? "`" : "~") + "{" + mark.length + ",}\\s*$");
        i += 1;
        while (i < lines.length && !close.test(lines[i])) { body.push(strip(lines[i], ind)); i += 1; }
        i += 1;
        out.push({ t: "code", lang: m[3].toLowerCase(), text: body.join("\n") });
        continue;
      }
      if ((m = HEAD_RE.exec(l))) { out.push(heading(m[1].length, m[2], ids)); i += 1; continue; }
      if (HR_RE.test(l)) { out.push({ t: "hr" }); i += 1; continue; }
      if (l.indexOf("|") >= 0 && i + 1 < lines.length && lines[i + 1].indexOf("-") >= 0 && SEP_RE.test(lines[i + 1])) {
        var head = cells(l), align = cells(lines[i + 1]).map(alignOf), rows = [];
        i += 2;
        while (i < lines.length && !blank(lines[i]) && lines[i].indexOf("|") >= 0) { rows.push(cells(lines[i])); i += 1; }
        out.push({ t: "table", head: head, align: align, rows: rows });
        continue;
      }
      if (QUOTE_RE.test(l)) {
        var inner = [];
        while (i < lines.length && QUOTE_RE.test(lines[i])) { inner.push(lines[i].replace(/^ {0,3}> ?/, "")); i += 1; }
        out.push({ t: "quote", blocks: parseBlocks(inner, ids) });
        continue;
      }
      if ((m = LIST_RE.exec(l))) { i = parseList(lines, i, ids, out); continue; }
      var para = [l.trim()];
      i += 1;
      while (i < lines.length && !blank(lines[i]) && !startsBlock(lines[i])) { para.push(lines[i].trim()); i += 1; }
      out.push({ t: "p", text: para.join("\n") });
    }
    return out;
  }
  function parseList(lines, i, ids, out) {
    var m = LIST_RE.exec(lines[i]), base = m[1].length, ordered = /\d/.test(m[2]);
    var list = { t: "list", ordered: ordered, start: ordered ? parseInt(m[2], 10) : 1, items: [] };
    while (i < lines.length) {
      m = LIST_RE.exec(lines[i]);
      if (!m || m[1].length > base + 1 || /\d/.test(m[2]) !== ordered) break;
      var content = m[1].length + m[2].length + (m[3].length > 4 ? 1 : Math.max(1, m[3].length));
      var body = [m[4]], prevBlank = false;
      i += 1;
      while (i < lines.length) {
        var l = lines[i];
        if (blank(l)) { body.push(""); prevBlank = true; i += 1; continue; }
        var ind = indentOf(l);
        if (ind >= content) { body.push(strip(l, content)); prevBlank = false; i += 1; continue; }
        if (LIST_RE.test(l) && ind > base) { body.push(strip(l, ind)); prevBlank = false; i += 1; continue; } // a nested list, shallow indent
        if (!prevBlank && !startsBlock(l)) { body.push(l.trim()); i += 1; continue; } // lazy continuation
        break;
      }
      while (body.length && body[body.length - 1] === "") { body.pop(); i -= 1; } // give trailing blanks back
      list.items.push({ blocks: parseBlocks(body, ids) });
      if (i < lines.length && blank(lines[i])) { // a blank line: the list goes on only with a sibling item
        var j = i; while (j < lines.length && blank(lines[j])) j += 1;
        var n = j < lines.length ? LIST_RE.exec(lines[j]) : null;
        if (!n || n[1].length > base + 1 || /\d/.test(n[2]) !== ordered) break;
        i = j;
      }
    }
    out.push(list);
    return i;
  }
  function heading(level, text, ids) {
    var base = slug(text), id = base, n = 0;
    while (Object.prototype.hasOwnProperty.call(ids, id)) { n += 1; id = base + "-" + n; }
    ids[id] = true;
    return { t: "h", level: level, text: text, id: id };
  }
  function parse(md) {
    var lines = String(md === null || md === undefined ? "" : md).replace(/\r\n?/g, "\n").split("\n").map(detab);
    return parseBlocks(lines, {});
  }

  // ---------- inline (pure) ----------
  function isAlnum(c) { return /[A-Za-z0-9]/.test(c || ""); }
  function push(out, node) {
    if (node.t === "text") {
      if (!node.v) return;
      var last = out[out.length - 1];
      if (last && last.t === "text") { last.v += node.v; return; }
    }
    out.push(node);
  }
  function bracket(s, i) { // index of the ] closing the [ at i, nesting counted, code spans skipped
    var depth = 0;
    for (var j = i; j < s.length; j += 1) {
      var c = s.charAt(j);
      if (c === "\\") { j += 1; continue; }
      if (c === "`") { var k = s.indexOf("`", j + 1); if (k < 0) return -1; j = k; continue; }
      if (c === "[") depth += 1;
      else if (c === "]") { depth -= 1; if (depth === 0) return j; }
    }
    return -1;
  }
  function target(s, j) { // (href "title") right after ] at j-1 → {href, end}
    if (s.charAt(j) !== "(") return null;
    var k = j, depth = 0; // balanced parentheses, as GitHub reads them: (a(b)c) is one target
    for (; k < s.length; k += 1) { var c = s.charAt(k); if (c === "(") depth += 1; else if (c === ")" && --depth === 0) break; }
    if (k >= s.length) return null;
    var inside = s.slice(j + 1, k).trim(), m = /^<?([^\s>]*)>?(?:\s+"[^"]*")?$/.exec(inside);
    return m ? { href: m[1], end: k + 1 } : null;
  }
  function inline(s) {
    s = String(s === null || s === undefined ? "" : s);
    var out = [], i = 0, m;
    while (i < s.length) {
      var c = s.charAt(i), rest = s.slice(i);
      if (c === "\\" && /[!-\/:-@\[-`{-~]/.test(s.charAt(i + 1))) { push(out, { t: "text", v: s.charAt(i + 1) }); i += 2; continue; }
      if (c === "`") {
        var run = /^`+/.exec(rest)[0], close = s.indexOf(run, i + run.length);
        while (close >= 0 && s.charAt(close + run.length) === "`") close = s.indexOf(run, close + run.length + 1);
        if (close >= 0) {
          var code = s.slice(i + run.length, close).replace(/\n/g, " ");
          if (/^ .* $/.test(code) && code.trim()) code = code.slice(1, -1);
          push(out, { t: "code", v: code }); i = close + run.length; continue;
        }
        push(out, { t: "text", v: run }); i += run.length; continue;
      }
      if (c === "!" && s.charAt(i + 1) === "[") {
        var e = bracket(s, i + 1), tg = e > 0 ? target(s, e + 1) : null;
        if (tg) { push(out, { t: "img", src: tg.href, alt: s.slice(i + 2, e) }); i = tg.end; continue; }
      }
      if (c === "[") {
        var e2 = bracket(s, i), tg2 = e2 > 0 ? target(s, e2 + 1) : null;
        if (tg2) { push(out, { t: "link", href: tg2.href, c: inline(s.slice(i + 1, e2)) }); i = tg2.end; continue; }
      }
      if (c === "<" && (m = /^<(https?:\/\/[^\s<>]+)>/.exec(rest))) { push(out, { t: "link", href: m[1], c: [{ t: "text", v: m[1] }] }); i += m[0].length; continue; }
      if ((c === "*" || c === "_") && s.charAt(i + 1) === c && !/\s/.test(s.charAt(i + 2) || " ") && !(c === "_" && isAlnum(s.charAt(i - 1)))) {
        var dd = c + c, k = i + 2;
        while ((k = s.indexOf(dd, k)) > i + 2 && (/\s/.test(s.charAt(k - 1)) || (c === "_" && isAlnum(s.charAt(k + 2))))) k += 1;
        if (k > i + 2) { push(out, { t: "strong", c: inline(s.slice(i + 2, k)) }); i = k + 2; continue; }
      }
      if ((c === "*" || c === "_") && s.charAt(i + 1) !== c && !/\s/.test(s.charAt(i + 1) || " ") && !isAlnum(s.charAt(i - 1))) {
        var k2 = i + 1;
        while ((k2 = s.indexOf(c, k2)) > i + 1 && (/\s/.test(s.charAt(k2 - 1)) || s.charAt(k2 + 1) === c || isAlnum(s.charAt(k2 + 1)))) k2 += 1;
        if (k2 > i + 1) { push(out, { t: "em", c: inline(s.slice(i + 1, k2)) }); i = k2 + 1; continue; }
      }
      var next = rest.slice(1).search(/[\\`!\[<*_]/);
      var len = next < 0 ? rest.length : next + 1;
      push(out, { t: "text", v: rest.slice(0, len) }); i += len;
    }
    return out;
  }
  function plain(nodes) {
    return nodes.map(function (n) {
      if (n.t === "text" || n.t === "code") return n.v;
      if (n.t === "img") return n.alt;
      return n.c ? plain(n.c) : "";
    }).join("");
  }
  // GitHub's heading anchors: plain text, lower case, punctuation dropped, each space a hyphen.
  function slug(text) {
    return plain(inline(text)).trim().toLowerCase().replace(/[^\p{L}\p{N}\s_-]/gu, "").replace(/\s/g, "-");
  }

  // ---------- links and images (pure) ----------
  function dec(v) { try { return decodeURIComponent(v); } catch (e) { return v; } }
  function link(href) {
    var h = String(href === null || href === undefined ? "" : href).replace(/[\u0000- \u007f]/g, "");
    if (!h) return null;
    if (h.charAt(0) === "#") return { kind: "anchor", anchor: dec(h.slice(1)) };
    if (/^https?:\/\/[^\/]/i.test(h)) return { kind: "external", url: h };
    if (/^[a-z][a-z0-9+.-]*:/i.test(h) || h.slice(0, 2) === "//") return null;
    var m = /^(?:\.\/)?([A-Za-z0-9][A-Za-z0-9_-]{0,79})\.md(?:#(.*))?$/.exec(h);
    return m ? { kind: "page", page: m[1], anchor: m[2] ? dec(m[2]) : "" } : null;
  }
  function imageSrc(src) {
    var h = String(src === null || src === undefined ? "" : src).replace(/[\u0000- \u007f]/g, "");
    var m = /^(?:\.\/)?images\/((?:[A-Za-z0-9][A-Za-z0-9_-]*\/)?[A-Za-z0-9][A-Za-z0-9_.-]*\.(?:png|jpe?g|gif|webp))$/i.exec(h);
    return m && m[1].indexOf("..") < 0 ? "/docs/images/" + m[1] : null;
  }

  // ---------- table of contents, title, search (pure) ----------
  function toc(blocks) {
    return blocks.filter(function (b) { return b.t === "h" && (b.level === 2 || b.level === 3); })
      .map(function (b) { return { level: b.level, id: b.id, text: plain(inline(b.text)) }; });
  }
  function title(blocks) {
    var h = blocks.filter(function (b) { return b.t === "h"; });
    var one = h.filter(function (b) { return b.level === 1; })[0] || h[0];
    return one ? plain(inline(one.text)) : "";
  }
  function textOf(b) {
    if (b.t === "p") return plain(inline(b.text));
    if (b.t === "code") return b.text;
    if (b.t === "h") return plain(inline(b.text));
    if (b.t === "quote") return b.blocks.map(textOf).join(" ");
    if (b.t === "list") return b.items.map(function (it) { return it.blocks.map(textOf).join(" "); }).join(" ");
    if (b.t === "table") return [b.head].concat(b.rows).map(function (r) { return r.map(function (c) { return plain(inline(c)); }).join(" "); }).join(" ");
    return "";
  }
  function search(pages, q, max) {
    var words = String(q || "").toLowerCase().split(/\s+/).filter(Boolean), out = [];
    if (!words.length) return out;
    (pages || []).forEach(function (pg) {
      var blocks = parse(pg.text), sec = null, secs = [];
      blocks.forEach(function (b) {
        if (b.t === "h" || !sec) { sec = { anchor: b.t === "h" ? b.id : "", heading: b.t === "h" ? plain(inline(b.text)) : (pg.title || pg.page), body: [] }; secs.push(sec); }
        if (b.t !== "h") sec.body.push(textOf(b));
      });
      secs.forEach(function (s) {
        var body = s.body.join(" ").replace(/\s+/g, " ").trim(), hay = (s.heading + " " + body).toLowerCase();
        if (!words.every(function (w) { return hay.indexOf(w) >= 0; })) return;
        var at = body.toLowerCase().indexOf(words[0]), from = Math.max(0, at - 50);
        var snippet = at < 0 ? body.slice(0, 120) : (from ? "…" : "") + body.slice(from, from + 120) + (from + 120 < body.length ? "…" : "");
        out.push({ page: pg.page, title: pg.title || pg.page, anchor: s.anchor, heading: s.heading, snippet: snippet });
      });
    });
    return out.slice(0, max || 50);
  }

  // ---------- deep links (pure): one "docs/<page>[#anchor]" item among the hash's &-separated items ----------
  function items(h) { return String(h || "").replace(/^#/, "").split("&").filter(function (x) { return x; }); }
  function fromHash(h) {
    var it = items(h).filter(function (x) { return x.indexOf("docs/") === 0; })[0];
    if (!it) return null;
    var rest = it.slice(5), k = rest.indexOf("#"), page = k < 0 ? rest : rest.slice(0, k);
    return PAGE_RE.test(page) ? { page: page, anchor: k < 0 ? "" : dec(rest.slice(k + 1)) } : null;
  }
  function withDocs(h, page, anchor) {
    var rest = items(h).filter(function (x) { return x.indexOf("docs/") !== 0; });
    if (page && PAGE_RE.test(page)) rest.push("docs/" + page + (anchor ? "#" + encodeURIComponent(anchor) : ""));
    return rest.length ? "#" + rest.join("&") : "";
  }

  // ---------- OS switch (pure): in a run of command blocks for both systems, the chosen one comes first ----------
  function codeOs(b) {
    if (!b || b.t !== "code") return null;
    if (/^(powershell|pwsh|ps1|ps)$/.test(b.lang)) return "windows";
    if (/^(bash|sh|shell|zsh|console)$/.test(b.lang)) return "unix";
    return null;
  }
  function labelOs(b) {
    if (!b || b.t !== "p" || !/^\*\*[^*\n]+\*\*:?$/.test(b.text.trim())) return null;
    return /windows|powershell/i.test(b.text) ? "windows" : /linux|macos|bash/i.test(b.text) ? "unix" : null;
  }
  function forOs(blocks, os) {
    if (os !== "windows") return blocks;
    var out = [], i = 0;
    function unitAt(j) {
      if (labelOs(blocks[j]) && codeOs(blocks[j + 1])) return { os: codeOs(blocks[j + 1]), b: [blocks[j], blocks[j + 1]] };
      if (codeOs(blocks[j])) return { os: codeOs(blocks[j]), b: [blocks[j]] };
      return null;
    }
    while (i < blocks.length) {
      var u = unitAt(i);
      if (!u) {
        var b = blocks[i];
        if (b.t === "list") b = { t: "list", ordered: b.ordered, start: b.start, items: b.items.map(function (it) { return { blocks: forOs(it.blocks, os) }; }) };
        else if (b.t === "quote") b = { t: "quote", blocks: forOs(b.blocks, os) };
        out.push(b); i += 1; continue;
      }
      var group = [];
      while (u) { group.push(u); i += u.b.length; u = unitAt(i); }
      var win = group.filter(function (g) { return g.os === "windows"; }), other = group.filter(function (g) { return g.os !== "windows"; });
      (win.length && other.length ? win.concat(other) : group).forEach(function (g) { out.push.apply(out, g.b); });
    }
    return out;
  }

  var api = { parse: parse, inline: inline, slug: slug, link: link, imageSrc: imageSrc, toc: toc, title: title,
    search: search, fromHash: fromHash, withDocs: withDocs, forOs: forOs, PAGE_RE: PAGE_RE };
  if (!doc || !win) return api;

  // ---------- DOM: renderer ----------
  function mk(tag, cls, text) { var e = doc.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
  var V = { open: false, page: "", anchor: "", hist: [], pos: -1, pages: null, cache: {}, online: "", opener: null, os: "unix", q: "" };
  function hrefFor(page, anchor) { return withDocs("", page, anchor); }
  function inlineDom(nodes, into) {
    nodes.forEach(function (n) {
      if (n.t === "text") into.appendChild(doc.createTextNode(n.v));
      else if (n.t === "code") into.appendChild(mk("code", null, n.v));
      else if (n.t === "strong" || n.t === "em") { var e = mk(n.t); inlineDom(n.c, e); into.appendChild(e); }
      else if (n.t === "img") {
        var src = imageSrc(n.src);
        if (!src) { into.appendChild(mk("span", "docs-noimg", "[" + (n.alt || "image") + "]")); return; }
        var im = mk("img"); im.src = src; im.alt = n.alt; im.loading = "lazy"; into.appendChild(im);
      } else if (n.t === "link") {
        var L = link(n.href), a;
        if (!L) { var sp = mk("span", "docs-nolink"); inlineDom(n.c, sp); into.appendChild(sp); return; }
        a = mk("a");
        if (L.kind === "external") { a.href = L.url; a.target = "_blank"; a.rel = "noopener noreferrer"; a.className = "docs-ext"; }
        else {
          var page = L.kind === "page" ? L.page : V.page;
          a.href = hrefFor(page, L.anchor);
          a.addEventListener("click", function (e) { e.preventDefault(); go(page, L.anchor, true); });
        }
        inlineDom(n.c, a); into.appendChild(a);
      }
    });
  }
  function copyBtn(text) {
    var b = mk("button", "docs-copy", "Copy"); b.type = "button"; b.setAttribute("aria-label", "Copy the commands");
    b.addEventListener("click", function () {
      var done = function (ok) { b.textContent = ok ? "Copied" : "Copy failed"; win.setTimeout(function () { b.textContent = "Copy"; }, 1500); };
      try { win.navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); }); } catch (e) { done(false); }
    });
    return b;
  }
  function renderBlocks(blocks, into) {
    blocks.forEach(function (b) {
      var e;
      if (b.t === "h") { e = mk("h" + b.level, "docs-h"); e.setAttribute("data-anchor", b.id); inlineDom(inline(b.text), e); }
      else if (b.t === "p") { e = mk("p"); inlineDom(inline(b.text), e); }
      else if (b.t === "hr") e = mk("hr");
      else if (b.t === "code") {
        e = mk("div", "docs-code"); if (b.lang) e.setAttribute("data-lang", b.lang);
        var pre = mk("pre"), code = mk("code", null, b.text); pre.appendChild(code);
        e.appendChild(copyBtn(b.text)); e.appendChild(pre);
      } else if (b.t === "quote") { e = mk("blockquote"); renderBlocks(b.blocks, e); }
      else if (b.t === "list") {
        e = mk(b.ordered ? "ol" : "ul"); if (b.ordered && b.start !== 1) e.start = b.start;
        b.items.forEach(function (it) {
          var li = mk("li");
          if (it.blocks.length === 1 && it.blocks[0].t === "p") inlineDom(inline(it.blocks[0].text), li); else renderBlocks(it.blocks, li);
          e.appendChild(li);
        });
      } else if (b.t === "table") {
        e = mk("div", "docs-table"); var t = mk("table"), th = mk("thead"), tr = mk("tr"), tb = mk("tbody");
        b.head.forEach(function (c, k) { var x = mk("th"); if (b.align[k]) x.style.textAlign = b.align[k]; inlineDom(inline(c), x); tr.appendChild(x); });
        th.appendChild(tr); t.appendChild(th);
        b.rows.forEach(function (r) {
          var row = mk("tr");
          b.head.forEach(function (_, k) { var x = mk("td"); if (b.align[k]) x.style.textAlign = b.align[k]; inlineDom(inline(r[k] || ""), x); row.appendChild(x); });
          tb.appendChild(row);
        });
        t.appendChild(tb); e.appendChild(t);
      }
      if (e) into.appendChild(e);
    });
  }

  // ---------- DOM: viewer ----------
  var E = null;
  function storeGet(k) { try { return win.localStorage.getItem(k); } catch (e) { return null; } }
  function storeSet(k, v) { try { win.localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  function build() {
    if (E) return E;
    E = {};
    var box = mk("div", "docs-view"); box.id = "docs-view"; box.hidden = true;
    box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); box.setAttribute("aria-labelledby", "docs-h");
    var bar = mk("div", "docs-bar");
    E.back = mk("button", "chip docs-back", "←"); E.back.setAttribute("aria-label", "Back");
    E.fwd = mk("button", "chip docs-fwd", "→"); E.fwd.setAttribute("aria-label", "Forward");
    E.head = mk("h2", "docs-title", "Docs"); E.head.id = "docs-h";
    E.q = mk("input", "docs-q"); E.q.type = "search"; E.q.id = "docs-q"; E.q.placeholder = "Search the docs"; E.q.setAttribute("aria-label", "Search the docs");
    var osl = mk("label", "docs-os-l", "Commands for ");
    E.os = mk("select", "docs-os"); E.os.id = "docs-os"; E.os.setAttribute("aria-label", "Show the commands for");
    [["unix", "Linux / macOS"], ["windows", "Windows"]].forEach(function (o) { var op = mk("option", null, o[1]); op.value = o[0]; E.os.appendChild(op); });
    osl.appendChild(E.os);
    E.list = mk("button", "chip docs-pages-btn", "Pages"); E.list.setAttribute("aria-expanded", "false"); E.list.setAttribute("aria-controls", "docs-nav");
    E.close = mk("button", "chip docs-close", "✕"); E.close.setAttribute("aria-label", "Close the docs");
    [E.back, E.fwd, E.list, E.close].forEach(function (b) { b.type = "button"; });
    [E.back, E.fwd, E.head, E.q, osl, E.list, E.close].forEach(function (x) { bar.appendChild(x); });
    var body = mk("div", "docs-body");
    E.nav = mk("nav", "docs-nav"); E.nav.id = "docs-nav"; E.nav.setAttribute("aria-label", "Docs pages");
    E.main = mk("article", "docs-page"); E.main.id = "docs-page"; E.main.tabIndex = -1;
    E.toc = mk("nav", "docs-toc"); E.toc.setAttribute("aria-label", "On this page");
    body.appendChild(E.nav); body.appendChild(E.main); body.appendChild(E.toc);
    box.appendChild(bar); box.appendChild(body);
    doc.body.appendChild(box); E.box = box;
    E.back.addEventListener("click", function () { step(-1); });
    E.fwd.addEventListener("click", function () { step(1); });
    E.close.addEventListener("click", function () { close(); });
    E.list.addEventListener("click", function () { var o = !box.classList.contains("docs-nav-open"); box.classList.toggle("docs-nav-open", o); E.list.setAttribute("aria-expanded", o ? "true" : "false"); });
    E.q.addEventListener("input", function () { V.q = E.q.value; if (V.q.trim()) runSearch(); else show(); });
    E.os.addEventListener("change", function () { V.os = E.os.value; storeSet("loopweb.docs.os", V.os); if (!V.q.trim()) show(); });
    // Escape: clears the search, else closes the viewer; first on the window so the page's own dialogs and panels
    // underneath do not react too; an open ⓘ popover closes first (tips.js)
    win.addEventListener("keydown", function (e) {
      if (e.key !== "Escape" || !V.open || e.defaultPrevented) return;
      if (win.LoopTips && win.LoopTips.isOpen && win.LoopTips.isOpen()) return;
      e.preventDefault(); e.stopPropagation();
      if (E.q.value) { E.q.value = ""; V.q = ""; show(); return; }
      close();
    }, true);
    V.os = storeGet("loopweb.docs.os") || (/win/i.test((win.navigator && win.navigator.platform) || "") ? "windows" : "unix");
    E.os.value = V.os;
    return E;
  }
  function getJson(url) {
    return win.fetch(url, { credentials: "same-origin" }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, data: j }; }, function () { return { ok: false, status: r.status, data: {} }; });
    });
  }
  function loadList() {
    if (V.pages) return Promise.resolve(V.pages);
    return getJson("/api/docs").then(function (r) {
      V.pages = (r.data && r.data.pages) || []; V.online = (r.data && r.data.online) || ""; drawNav(); return V.pages;
    }, function () { V.pages = []; drawNav(); return V.pages; });
  }
  function loadPage(page) {
    if (V.cache[page]) return Promise.resolve(V.cache[page]);
    return getJson("/api/docs/" + encodeURIComponent(page)).then(function (r) {
      var v = r.ok ? { page: page, title: r.data.title || page, text: String(r.data.text || "") }
        : { page: page, missing: r.status === 404, online: r.data && r.data.online, error: (r.data && r.data.error) || ("HTTP " + r.status) };
      if (r.ok) V.cache[page] = v;
      return v;
    }, function (e) { return { page: page, error: "Could not reach the dashboard server (" + (e && e.message || e) + ")." }; });
  }
  function drawNav() {
    if (!E) return;
    while (E.nav.firstChild) E.nav.removeChild(E.nav.firstChild);
    var ul = mk("ul");
    if (!V.pages.length) E.nav.appendChild(mk("p", "muted", "No docs are installed with this kit. Run setup again to install them."));
    V.pages.forEach(function (p) {
      var li = mk("li"), a = mk("a", null, p.title || p.page);
      a.href = hrefFor(p.page, ""); a.setAttribute("data-page", p.page);
      if (p.page === V.page) a.setAttribute("aria-current", "page");
      a.addEventListener("click", function (e) { e.preventDefault(); go(p.page, "", true); });
      li.appendChild(a); ul.appendChild(li);
    });
    E.nav.appendChild(ul);
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); }
  function trouble(into) {
    var p = mk("p", "docs-help"), a = mk("a", null, "Troubleshooting");
    a.href = hrefFor("troubleshooting", ""); a.addEventListener("click", function (e) { e.preventDefault(); go("troubleshooting", "", true); });
    p.appendChild(doc.createTextNode("If something does not work, see ")); p.appendChild(a); p.appendChild(doc.createTextNode("."));
    into.appendChild(p);
  }
  function showError(v) {
    clear(E.main); clear(E.toc); E.main.removeAttribute("data-page");
    E.main.appendChild(mk("h1", "docs-h", v.missing ? "Page not installed" : "Could not load the page"));
    E.main.appendChild(mk("p", "docs-err", v.missing ? "This page (" + v.page + ") is not installed with this kit version." : v.error));
    var on = link(v.online || V.online);
    if (on && on.kind === "external") {
      var p = mk("p"), a = mk("a", "docs-ext", "Read the docs on GitHub"); a.href = on.url; a.target = "_blank"; a.rel = "noopener noreferrer";
      p.appendChild(a); E.main.appendChild(p);
    }
    trouble(E.main);
  }
  function scrollTo(anchor) {
    var hit = null;
    if (anchor) Array.prototype.some.call(E.main.querySelectorAll("[data-anchor]"), function (h) { if (h.getAttribute("data-anchor") === anchor) { hit = h; return true; } return false; });
    if (hit && hit.scrollIntoView) hit.scrollIntoView({ block: "start" }); else E.main.scrollTop = 0;
  }
  var seq = 0;
  function show() {
    var page = V.page, anchor = V.anchor, my = ++seq;
    E.back.disabled = V.pos <= 0; E.fwd.disabled = V.pos >= V.hist.length - 1;
    Array.prototype.forEach.call(E.nav.querySelectorAll("a[data-page]"), function (a) {
      if (a.getAttribute("data-page") === page) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    return loadPage(page).then(function (v) {
      if (my !== seq) return;
      if (!v.text && v.text !== "") { showError(v); return; }
      var blocks = forOs(parse(v.text), V.os);
      clear(E.main); clear(E.toc);
      renderBlocks(blocks, E.main);
      E.main.setAttribute("data-page", page);
      var t = toc(blocks);
      if (t.length) {
        E.toc.appendChild(mk("p", "docs-toc-h", "On this page"));
        var ul = mk("ul");
        t.forEach(function (x) {
          var li = mk("li", "docs-toc-" + x.level), a = mk("a", null, x.text); a.href = hrefFor(page, x.id);
          a.addEventListener("click", function (e) { e.preventDefault(); go(page, x.id, true); });
          li.appendChild(a); ul.appendChild(li);
        });
        E.toc.appendChild(ul);
      }
      if (!E.box.contains(doc.activeElement)) E.main.focus({ preventScroll: true }); // the clicked link was drawn over
      scrollTo(anchor);
      // an image above the section grows when it loads: keep the section in place (unless the reader moved on)
      Array.prototype.forEach.call(E.main.querySelectorAll("img"), function (im) {
        if (!im.complete) im.addEventListener("load", function () { if (my === seq && V.anchor === anchor && anchor) scrollTo(anchor); });
      });
    });
  }
  function runSearch() {
    var q = V.q, my = ++seq;
    loadList().then(function (pages) {
      return Promise.all(pages.map(function (p) { return loadPage(p.page); }));
    }).then(function (all) {
      if (my !== seq) return;
      var res = search(all.filter(function (v) { return v.text !== undefined; }), q);
      clear(E.main); clear(E.toc); E.main.removeAttribute("data-page"); // a result on this page draws it again
      E.main.appendChild(mk("h1", "docs-h", "Search: " + q.trim()));
      if (!res.length) { E.main.appendChild(mk("p", "muted", "Nothing found. Try fewer or other words.")); return; }
      var ul = mk("ul", "docs-results");
      res.forEach(function (r) {
        var li = mk("li"), a = mk("a", null, r.title + (r.anchor ? " › " + r.heading : ""));
        a.href = hrefFor(r.page, r.anchor);
        a.addEventListener("click", function (e) { e.preventDefault(); E.q.value = ""; V.q = ""; go(r.page, r.anchor, true); });
        li.appendChild(a); li.appendChild(mk("p", "muted", r.snippet)); ul.appendChild(li);
      });
      E.main.appendChild(ul);
    });
  }
  function setHash() {
    var h = V.open ? withDocs(win.location.hash, V.page, V.anchor) : withDocs(win.location.hash, null);
    if (h === (win.location.hash || "")) return;
    try { win.history.replaceState(null, "", win.location.pathname + win.location.search + h); } catch (e) { /* still works */ }
  }
  function go(page, anchor, push) {
    if (!PAGE_RE.test(page || "")) page = "README";
    if (push) { V.hist = V.hist.slice(0, V.pos + 1); V.hist.push({ page: page, anchor: anchor || "" }); V.pos = V.hist.length - 1; }
    if (page === V.page && !V.q && E.main.getAttribute("data-page") === page) {
      V.anchor = anchor || ""; setHash(); scrollTo(V.anchor); E.back.disabled = V.pos <= 0; E.fwd.disabled = V.pos >= V.hist.length - 1; return Promise.resolve();
    }
    V.page = page; V.anchor = anchor || ""; setHash();
    return show();
  }
  function step(d) {
    var n = V.pos + d;
    if (n < 0 || n >= V.hist.length) return;
    V.pos = n; E.q.value = ""; V.q = "";
    go(V.hist[n].page, V.hist[n].anchor, false);
  }
  function open(page, anchor) {
    build();
    if (!V.open) {
      V.opener = doc.activeElement; V.open = true; E.box.hidden = false; doc.documentElement.classList.add("docs-on");
      var btn = doc.getElementById("docs-open"); if (btn) btn.setAttribute("aria-expanded", "true");
    }
    loadList();
    var r = go(page || V.page || "README", anchor || "", true);
    E.main.focus();
    return r;
  }
  function close() {
    if (!V.open) return;
    V.open = false; E.box.hidden = true; doc.documentElement.classList.remove("docs-on"); setHash();
    var btn = doc.getElementById("docs-open"); if (btn) btn.setAttribute("aria-expanded", "false");
    var o = V.opener; V.opener = null;
    if (o && o.isConnected && o.focus) o.focus();
  }
  // "Learn more →" for ⓘ tips and card dialogs: target "page" or "page#anchor" (the page may not exist yet).
  function learnLink(targetSpec, onGo) {
    var t = String(targetSpec || ""), k = t.indexOf("#"), page = k < 0 ? t : t.slice(0, k), anchor = k < 0 ? "" : t.slice(k + 1);
    if (!PAGE_RE.test(page)) return null;
    var a = mk("a", "docs-learn", "Learn more →"); a.href = hrefFor(page, anchor);
    a.addEventListener("click", function (e) { e.preventDefault(); if (onGo) onGo(); open(page, anchor); });
    return a;
  }
  api.open = open; api.close = close; api.learnLink = learnLink; api.isOpen = function () { return V.open; };
  function boot() {
    var btn = doc.getElementById("docs-open");
    if (btn) btn.addEventListener("click", function () { if (V.open) close(); else open(V.page || "README", ""); });
    var d = fromHash(win.location.hash);
    if (d) open(d.page, d.anchor);
    win.addEventListener("hashchange", function () {
      var x = fromHash(win.location.hash);
      if (x && (!V.open || x.page !== V.page || x.anchor !== V.anchor)) open(x.page, x.anchor);
    });
  }
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", boot); else win.setTimeout(boot, 0);
  return api;
});
