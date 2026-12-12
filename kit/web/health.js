"use strict";
/* The top bar's health. This machine's figure
   chips (load per processor, CPU pressure or processor use, free memory, free disk) and one liveness chip for the
   runners, coloured by the machine policy's warning levels; a click opens a popover with every figure, its warning
   level, a 24-hour graph, every monitored runner and the dashboard's uptime. Data: GET /api/health (no token) every
   20 s while the page is visible, with ?history=1 when the popover opens and every 60 s while it stays open. The
   chips are built once and updated in place (text and data-state only when they change), so live updates never
   flicker. Text only (textContent), no inline style (CSP). Browser: window.LoopHealth; Node tests: module.exports. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else {
    root.LoopHealth = api;
    if (root.document) api.mount(root.document, root);
  }
})(typeof window !== "undefined" ? window : this, function () {
  var POLL_MS = 20000, HIST_MS = 60000, SVGNS = "http://www.w3.org/2000/svg", GW = 160, GH = 30;
  var TIPS = {
    load: "Load per processor: how many tasks wait for each processor, on average over 5 minutes. 1 means every processor is fully used.",
    cpu: "CPU pressure: the share of the last minute in which tasks had to wait for a processor.",
    busy: "Processors busy: how much of the processors' time is in use right now.",
    mem: "Free memory: how much of this computer's memory is still free.",
    disk: "Free disk: the free space on the fullest disk that holds a project or Loopster.",
    live: "Runners: whether Loopster is working on your projects. Red means a runner stopped without being asked."
  };
  var STATE_WORDS = { ok: "fine", warn: "above its warning level", bad: "far above its warning level", idle: "nothing running" };
  var RUNNER_WORDS = { running: "running", stopped: "stopped", stopped_unexpectedly: "stopped unexpectedly" };
  var ORDER = { bad: 3, warn: 2, ok: 1, idle: 0 };

  function num(v) { return typeof v === "number" && isFinite(v); }

  // The chips in order: the figures this machine has, then the liveness chip. [{key, text, state, tip}]
  function chips(ans) {
    var out = [];
    ((ans && ans.figures) || []).forEach(function (f) {
      if (!f || !f.key) return;
      out.push({ key: f.key, text: String(f.text || ""), state: f.state || "ok",
        tip: (TIPS[f.key] || f.label || "") + " Now: " + (f.text || "") + " (" + (f.level_text || "") + ")." });
    });
    var live = ans && ans.live;
    if (live) out.push({ key: "live", text: String(live.text || ""), state: live.state || "idle", tip: TIPS.live + " Now: " + live.text + "." });
    return out;
  }

  function worst(list) {
    var w = "idle";
    (list || []).forEach(function (c) { if ((ORDER[c.state] || 0) > (ORDER[w] || 0)) w = c.state; });
    return w;
  }

  function fmtSpan(secs) {
    secs = Math.max(0, Math.floor(secs || 0));
    var d = Math.floor(secs / 86400), h = Math.floor(secs % 86400 / 3600), m = Math.floor(secs % 3600 / 60);
    if (d) return d + " d " + h + " h";
    if (h) return h + " h " + m + " min";
    if (m) return m + " min";
    return "under a minute";
  }

  function fmtSeen(epoch, win) {
    if (!num(epoch)) return "";
    var V = win && win.LoopView;
    if (V && V.fmtTime) { try { return V.fmtTime(epoch); } catch (e) { /* plain below */ } }
    return new Date(epoch * 1000).toLocaleString();
  }

  // One figure's points [[t, value], …] from the history.
  function series(history, key) {
    var out = [];
    (history || []).forEach(function (s) { if (s && num(s.t) && num(s[key])) out.push([s.t, s[key]]); });
    return out;
  }

  // The value range a figure's graph shows: percentages 0–100, others 0 to above the largest value and the level.
  function yRange(key, points, level) {
    if (key === "cpu" || key === "busy" || key === "mem") return [0, 100];
    var hi = num(level) ? level : 0;
    points.forEach(function (p) { if (p[1] > hi) hi = p[1]; });
    return [0, hi > 0 ? hi * 1.15 : 1];
  }

  // The SVG path of a graph in a GW × GH box ("" with fewer than two points); t0/t1 the time span shown.
  function pathD(points, t0, t1, lo, hi, w, h) {
    if (!points || points.length < 2) return "";
    w = w || GW; h = h || GH;
    var span = t1 > t0 ? t1 - t0 : 1, rng = hi > lo ? hi - lo : 1;
    return points.map(function (p, i) {
      var x = (p[0] - t0) / span * w, y = h - (Math.min(Math.max(p[1], lo), hi) - lo) / rng * h;
      return (i ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1);
    }).join(" ");
  }

  function levelY(level, lo, hi, h) {
    if (!num(level) || level < lo || level > hi) return null;
    h = h || GH;
    return +(h - (level - lo) / (hi - lo) * h).toFixed(1);
  }

  // Everything the popover shows, from one answer (with or without history).
  function popoverView(ans, now, win) {
    ans = ans || {};
    var hist = ans.history || null, t1 = hist && hist.length ? hist[hist.length - 1].t : null, t0 = hist && hist.length ? hist[0].t : null;
    var rows = (ans.figures || []).map(function (f) {
      var pts = series(hist, f.key), r = yRange(f.key, pts, f.level);
      return { key: f.key, label: f.label || f.key, text: f.value_text || f.text || "", levelText: f.level_text || "", state: f.state || "ok",
        d: pathD(pts, t0, t1, r[0], r[1]), levelY: levelY(f.level, r[0], r[1]) };
    });
    var runPts = series(hist, "run"), runHi = 1;
    runPts.forEach(function (p) { if (p[1] > runHi) runHi = p[1]; });
    var runners = (ans.runners || []).map(function (r) {
      var detail = "";
      if (r.state === "stopped_unexpectedly") {
        detail = (r.cause_text ? "because " + r.cause_text : "") + (num(r.last_seen) ? (r.cause_text ? ", " : "") + "last seen " + fmtSeen(r.last_seen, win) : "");
      }
      return { id: r.id, name: r.name || r.id, state: r.state, word: RUNNER_WORDS[r.state] || r.state, detail: detail };
    });
    var live = ans.live || { state: "idle", text: "" };
    return { rows: rows, runners: runners, live: { state: live.state, text: live.text, d: pathD(runPts, t0, t1, 0, runHi * 1.15) },
      span: t0 !== null && t1 > t0 ? "Graphs: the last " + fmtSpan(t1 - t0) + (t1 - t0 >= 23.5 * 3600 ? "" : " (the dashboard keeps 24 hours)") : "Graphs appear after a few minutes.",
      up: ans.web && num(ans.web.up_secs) ? "The web dashboard has been up for " + fmtSpan(ans.web.up_secs) + "." : "",
      read: num(ans.read_at) ? "Figures read at " + fmtSeen(ans.read_at, win) + "." : "No figures read yet." };
  }

  function histKey(history) {
    return history && history.length ? history.length + ":" + history[0].t + ":" + history[history.length - 1].t : "";
  }

  // ---- the DOM part --------------------------------------------------------------------------------------------
  function mount(doc, win) {
    var host = doc.getElementById("health-nav");
    if (!host || host.getAttribute("data-mounted")) return null;
    host.setAttribute("data-mounted", "1");
    function el(tag, cls, text) {
      var n = doc.createElement(tag);
      if (cls) n.className = cls;
      if (text !== undefined && text !== null) n.textContent = text;
      return n;
    }
    function setText(n, t) { if (n.textContent !== t) n.textContent = t; }
    function setAttr(n, a, v) { if (n.getAttribute(a) !== v) n.setAttribute(a, v); }
    function svg(cls) {
      var s = doc.createElementNS(SVGNS, "svg");
      s.setAttribute("class", cls); s.setAttribute("viewBox", "0 0 " + GW + " " + GH);
      s.setAttribute("preserveAspectRatio", "none"); s.setAttribute("aria-hidden", "true");
      var lvl = doc.createElementNS(SVGNS, "line");
      lvl.setAttribute("class", "hn-level"); lvl.setAttribute("x1", "0"); lvl.setAttribute("x2", String(GW));
      var p = doc.createElementNS(SVGNS, "path");
      p.setAttribute("class", "hn-line");
      s.appendChild(lvl); s.appendChild(p);
      return { svg: s, level: lvl, path: p };
    }

    var btn = el("button", "hn-btn");
    btn.type = "button";
    btn.setAttribute("aria-haspopup", "dialog"); btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-controls", "health-pop");
    var dot = el("span", "hn-dot"); dot.setAttribute("data-state", "idle"); dot.setAttribute("aria-hidden", "true");
    var list = el("span", "hn-chips");
    btn.appendChild(dot); btn.appendChild(list);
    var pop = el("div", "hn-pop");
    pop.id = "health-pop"; pop.setAttribute("role", "dialog"); pop.setAttribute("aria-label", "This computer's health");
    pop.hidden = true;
    host.appendChild(btn); host.appendChild(pop);

    var chipEls = {}, ans = null, open = false, drawn = "", runSig = "", lastHist = 0, popRows = {};
    var pHead = el("div", "hn-pop-head"), pTitle = el("strong", null, "This computer"), pRead = el("span", "muted small");
    pHead.appendChild(pTitle); pHead.appendChild(pRead);
    var pRows = el("div", "hn-rows"), pRunHead = el("div", "hn-sub", "Runners"), pLive = el("div", "hn-row hn-live");
    var pRunners = el("ul", "hn-runners"), pFoot = el("p", "muted small hn-foot"), pSpan = el("p", "muted small hn-span");
    var pHint = el("p", "muted small", "The warning levels are in Settings, on the Machine tab.");
    var liveText = el("span", "hn-val"), liveGraph = svg("hn-graph");
    pLive.appendChild(el("span", "hn-label", "Running now")); pLive.appendChild(liveText); pLive.appendChild(liveGraph.svg);
    [pHead, pRows, pSpan, pRunHead, pLive, pRunners, pFoot, pHint].forEach(function (n) { pop.appendChild(n); });

    function paint() {
      var list2 = chips(ans), seen = {};
      list2.forEach(function (c, i) {
        var n = chipEls[c.key];
        if (!n) {
          n = el("span", "hn-chip"); n.setAttribute("data-key", c.key);
          chipEls[c.key] = n;
        }
        if (list.children[i] !== n) list.insertBefore(n, list.children[i] || null);
        setText(n, c.text); setAttr(n, "data-state", c.state); setAttr(n, "title", c.tip);
        seen[c.key] = true;
      });
      Object.keys(chipEls).forEach(function (k) {
        if (!seen[k]) { if (chipEls[k].parentNode) chipEls[k].parentNode.removeChild(chipEls[k]); delete chipEls[k]; }
      });
      var w = list2.length ? worst(list2) : "idle";
      setAttr(dot, "data-state", w);
      setAttr(btn, "aria-label", "This computer's health: " + (STATE_WORDS[w] || w) + ". " +
        list2.map(function (c) { return c.text; }).join(", ") + ". Open for details.");
      if (open) paintPop();
    }

    function paintPop() {
      var v = popoverView(ans, Date.now() / 1000, win), keep = {};
      setText(pRead, v.read);
      v.rows.forEach(function (r, i) {
        var row = popRows[r.key];
        if (!row) {
          row = { node: el("div", "hn-row"), label: el("span", "hn-label"), val: el("span", "hn-val"), lvl: el("span", "hn-lvl muted small"), g: svg("hn-graph") };
          row.node.appendChild(row.label); row.node.appendChild(row.val); row.node.appendChild(row.g.svg); row.node.appendChild(row.lvl);
          popRows[r.key] = row;
          drawn = null; // a new row draws its graph at once
        }
        if (pRows.children[i] !== row.node) pRows.insertBefore(row.node, pRows.children[i] || null);
        setText(row.label, r.label); setText(row.val, r.text); setText(row.lvl, r.levelText);
        setAttr(row.node, "data-state", r.state);
        keep[r.key] = true;
      });
      Object.keys(popRows).forEach(function (k) {
        if (!keep[k]) { if (popRows[k].node.parentNode) pRows.removeChild(popRows[k].node); delete popRows[k]; }
      });
      setText(liveText, v.live.text); setAttr(pLive, "data-state", v.live.state);
      var hk = histKey(ans && ans.history);
      if (hk !== drawn) { // graphs only when the samples changed
        v.rows.forEach(function (r) {
          var g = popRows[r.key].g;
          setAttr(g.path, "d", r.d || "M0 0");
          setAttr(g.svg, "data-empty", r.d ? "no" : "yes");
          if (r.levelY === null) setAttr(g.level, "data-off", "yes");
          else { setAttr(g.level, "data-off", "no"); setAttr(g.level, "y1", String(r.levelY)); setAttr(g.level, "y2", String(r.levelY)); }
        });
        setAttr(liveGraph.path, "d", v.live.d || "M0 0"); setAttr(liveGraph.svg, "data-empty", v.live.d ? "no" : "yes");
        setAttr(liveGraph.level, "data-off", "yes");
        drawn = hk;
      }
      setText(pSpan, v.span);
      var sig = JSON.stringify(v.runners);
      if (sig !== runSig) {
        runSig = sig;
        while (pRunners.firstChild) pRunners.removeChild(pRunners.firstChild);
        if (!v.runners.length) pRunners.appendChild(el("li", "muted", "No monitored projects."));
        v.runners.forEach(function (r) {
          var li = el("li", "hn-runner"), d = el("span", "dot hn-rdot");
          d.setAttribute("data-state", r.state === "running" ? "ok" : (r.state === "stopped_unexpectedly" ? "bad" : "idle"));
          li.appendChild(d); li.appendChild(el("span", "hn-rname", r.name)); li.appendChild(el("span", "hn-rstate", r.word));
          if (r.detail) li.appendChild(el("span", "hn-rdetail muted small", r.detail));
          pRunners.appendChild(li);
        });
      }
      setText(pFoot, v.up);
    }

    function hidden() {
      return doc.visibilityState === "hidden" || doc.documentElement.getAttribute("data-health") === "off";
    }
    function load(hist) {
      if (!win.fetch) return;
      win.fetch("/api/health" + (hist ? "?history=1" : ""), { cache: "no-store", credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
        .then(function (d) {
          if (!hist && ans && ans.history) d.history = ans.history; // keep the graphs between the 20 s reads
          if (hist) lastHist = Date.now();
          ans = d; setAttr(host, "data-conn", "live"); paint();
        }, function () { setAttr(host, "data-conn", "lost"); });
    }
    function tick() {
      if (hidden()) return;
      load(open && Date.now() - lastHist >= HIST_MS - 1000);
    }
    function setOpen(on) {
      open = on; pop.hidden = !on; btn.setAttribute("aria-expanded", on ? "true" : "false");
      if (on) { paintPop(); load(true); }
    }
    btn.addEventListener("click", function () { setOpen(!open); });
    doc.addEventListener("keydown", function (e) {
      if (open && (e.key === "Escape" || e.key === "Esc")) { setOpen(false); btn.focus(); }
    });
    doc.addEventListener("click", function (e) { if (open && !host.contains(e.target)) setOpen(false); });
    doc.addEventListener("visibilitychange", function () { if (!hidden()) load(open); });
    win.addEventListener("loopster:view", function () { if (!hidden() && !ans) load(false); });
    load(false);
    win.setInterval(tick, POLL_MS);
    return { host: host, paint: function (d) { ans = d; paint(); }, open: setOpen };
  }

  return { chips: chips, worst: worst, fmtSpan: fmtSpan, series: series, yRange: yRange, pathD: pathD, levelY: levelY,
    popoverView: popoverView, histKey: histKey, mount: mount, POLL_MS: POLL_MS, HIST_MS: HIST_MS, TIPS: TIPS };
});
