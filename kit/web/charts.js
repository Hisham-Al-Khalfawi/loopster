/* Loopster web dashboard: chart module (CHARTS §§ 6–7). Plain script, no library, no build step.
   Browser: defines window.LoopCharts. Node tests: module.exports (pure functions only need no DOM).
   CSP rules: SVG through createElementNS, textContent only, colours through CSS classes, positions through
   SVG presentation attributes or the CSSOM (element.style), never a style attribute or innerHTML. */
(function (root, factory) {
  var api = factory(root);
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopCharts = api;
})(typeof window !== "undefined" ? window : this, function (root) {
  "use strict";
  var M = 60, H = 3600, D = 86400;
  var DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var LADDER = ["haiku-low", "sonnet-medium", "sonnet-high", "sonnet-xhigh", "opus-medium", "opus-high", "opus-xhigh", "fable-high"];

  function num(v) { return typeof v === "number" && isFinite(v); }
  function clean(v) { return +(+v).toPrecision(12); } // 0.6000000000000001 → 0.6
  function r2(v) { return Math.round(v * 100) / 100; }
  function pad(n) { return (n < 10 ? "0" : "") + n; }

  // ---------- scales ----------
  function niceStep(lo, hi, count) { // 1, 2, 5 × 10^k step giving about `count` intervals
    var span = Math.abs(hi - lo), raw = span / Math.max(1, count || 5);
    if (!(raw > 0)) return 1;
    var power = Math.floor(Math.log10(raw)), err = raw / Math.pow(10, power);
    var f = err >= Math.sqrt(50) ? 10 : err >= Math.sqrt(10) ? 5 : err >= Math.sqrt(2) ? 2 : 1;
    return clean(f * Math.pow(10, power));
  }
  function linearTicks(lo, hi, count) {
    if (lo > hi) { var s = lo; lo = hi; hi = s; }
    if (lo === hi) return [clean(lo)];
    var step = niceStep(lo, hi, count), out = [];
    for (var i = Math.ceil(lo / step - 1e-9), e = Math.floor(hi / step + 1e-9); i <= e; i++) out.push(clean(i * step));
    return out;
  }
  function scaleLinear() {
    var d = [0, 1], r = [0, 1];
    function s(v) { var span = d[1] - d[0]; return r[0] + (span ? (v - d[0]) / span : 0.5) * (r[1] - r[0]); }
    s.domain = function (x) { if (!arguments.length) return d.slice(); d = [+x[0], +x[1]]; return s; };
    s.range = function (x) { if (!arguments.length) return r.slice(); r = [+x[0], +x[1]]; return s; };
    s.invert = function (p) { var span = r[1] - r[0]; return d[0] + (span ? (p - r[0]) / span : 0) * (d[1] - d[0]); };
    s.ticks = function (n) { return linearTicks(d[0], d[1], n || 5); };
    s.nice = function (n) {
      for (var k = 0; k < 4; k++) {
        var step = niceStep(d[0], d[1], n || 5), a = clean(Math.floor(d[0] / step) * step), b = clean(Math.ceil(d[1] / step) * step);
        if (a === d[0] && b === d[1]) break;
        d = [a, b];
      }
      return s;
    };
    s.copy = function () { return scaleLinear().domain(d).range(r); };
    s.kind = "linear";
    return s;
  }
  function scaleLog() {
    var d = [1, 10], r = [0, 1];
    function lg(v) { return Math.log10(v > 0 ? v : d[0]); }
    function s(v) { var a = lg(d[0]), b = lg(d[1]); return r[0] + (b - a ? (lg(v) - a) / (b - a) : 0.5) * (r[1] - r[0]); }
    s.domain = function (x) { if (!arguments.length) return d.slice(); d = [+x[0] > 0 ? +x[0] : 1, +x[1] > 0 ? +x[1] : 10]; return s; };
    s.range = function (x) { if (!arguments.length) return r.slice(); r = [+x[0], +x[1]]; return s; };
    s.invert = function (p) { var a = lg(d[0]), b = lg(d[1]), f = r[1] - r[0] ? (p - r[0]) / (r[1] - r[0]) : 0; return clean(Math.pow(10, a + f * (b - a))); };
    s.ticks = function () {
      var lo = Math.min(d[0], d[1]), hi = Math.max(d[0], d[1]), out = [];
      var mant = Math.log10(hi / lo) < 3 ? [1, 2, 5] : [1];
      for (var p = Math.floor(Math.log10(lo)); p <= Math.ceil(Math.log10(hi)); p++)
        mant.forEach(function (m) { var v = clean(m * Math.pow(10, p)); if (v >= lo * (1 - 1e-9) && v <= hi * (1 + 1e-9)) out.push(v); });
      return out;
    };
    s.nice = function () { d = [clean(Math.pow(10, Math.floor(Math.log10(d[0])))), clean(Math.pow(10, Math.ceil(Math.log10(d[1]))))]; return s; };
    s.copy = function () { return scaleLog().domain(d).range(r); };
    s.kind = "log";
    return s;
  }
  function scaleBand() {
    var dom = [], r = [0, 1], pi = 0, po = 0, step = 0, start = 0, bw = 0, index = {};
    function rescale() {
      var n = dom.length, span = r[1] - r[0];
      step = span / Math.max(1, n - pi + 2 * po);
      start = r[0] + (span - step * (n - pi)) * 0.5;
      bw = step * (1 - pi);
    }
    function s(v) { return Object.prototype.hasOwnProperty.call(index, v) ? start + step * index[v] : undefined; }
    s.domain = function (x) { if (!arguments.length) return dom.slice(); dom = x.slice(); index = {}; dom.forEach(function (k, i) { index[k] = i; }); rescale(); return s; };
    s.range = function (x) { if (!arguments.length) return r.slice(); r = [+x[0], +x[1]]; rescale(); return s; };
    s.padding = function (p) { pi = po = +p; rescale(); return s; };
    s.paddingInner = function (p) { pi = +p; rescale(); return s; };
    s.paddingOuter = function (p) { po = +p; rescale(); return s; };
    s.bandwidth = function () { return bw; };
    s.step = function () { return step; };
    s.kind = "band";
    return s;
  }

  // ---------- time: zone-aware ticks and formats (§ 7.4); tz = minutes east of UTC, fixed offset ----------
  var TIME_STEPS = [15 * M, 30 * M, H, 2 * H, 3 * H, 6 * H, 12 * H, D, 2 * D, 7 * D, 30 * D, 90 * D, 365 * D];
  function timeStep(span, count) {
    for (var i = 0; i < TIME_STEPS.length; i++) if (span / TIME_STEPS[i] <= (count || 6)) return TIME_STEPS[i];
    return TIME_STEPS[TIME_STEPS.length - 1];
  }
  function local(t, tz) { return new Date((t + (tz || 0) * 60) * 1000); } // read with getUTC*
  function timeTicks(t0, t1, step, tz) {
    var off = (tz || 0) * 60, out = [], t;
    if (!(t1 >= t0) || !(step > 0)) return out;
    if (step >= 30 * D) { // first of every k-th month in the zone
      var k = Math.max(1, Math.round(step / (30 * D))), d0 = local(t0, tz), y = d0.getUTCFullYear(), m = d0.getUTCMonth();
      m = Math.ceil(m / k) * k;
      for (var guard = 0; guard < 2000; guard++, m += k) {
        t = Date.UTC(y, m, 1) / 1000 - off;
        if (t < t0) continue;
        if (t > t1) break;
        out.push(t);
      }
      return out;
    }
    var base = step === 7 * D ? 4 * D : 0; // weeks start on Monday (5 Jan 1970 was a Monday)
    t = Math.ceil((t0 + off - base) / step) * step + base - off;
    for (; t <= t1 && out.length < 1000; t += step) out.push(t);
    return out;
  }
  function tzLabel(min) {
    min = min || 0;
    var a = Math.abs(min);
    return "GMT" + (min < 0 ? "−" : "+") + Math.floor(a / 60) + (a % 60 ? ":" + pad(a % 60) : "");
  }
  function hmOf(d) { // honours the View menu clock (OWNER-UX § 5); 24 h without view.js
    var V = root.LoopView;
    return V && V.fmtHM ? V.fmtHM(d.getUTCHours(), d.getUTCMinutes()) : pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes());
  }
  function formatTick(t, step, tz, span) {
    var d = local(t, tz), hm = hmOf(d);
    if (span === undefined || span === null) span = (step || H) * 6;
    if (span < 36 * H) return hm;
    if (span <= 10 * D) {
      if (d.getUTCHours() === 0 && d.getUTCMinutes() === 0) return DAYS[d.getUTCDay()] + " " + d.getUTCDate() + " " + MONTHS[d.getUTCMonth()];
      return DAYS[d.getUTCDay()] + " " + hm;
    }
    return d.getUTCDate() + " " + MONTHS[d.getUTCMonth()];
  }
  function formatTime(t, tz) { // exact local time for tooltips
    if (!num(t)) return "–";
    var d = local(t, tz);
    return DAYS[d.getUTCDay()] + " " + d.getUTCDate() + " " + MONTHS[d.getUTCMonth()] + " " +
      hmOf(d) + " " + tzLabel(tz);
  }
  function scaleTime() {
    var s = scaleLinear(), zone = 0, base = s.ticks;
    s.tz = function (m) { if (!arguments.length) return zone; zone = +m || 0; return s; };
    s.step = function (n) { var d = s.domain(); return timeStep(d[1] - d[0], n || 6); };
    s.ticks = function (n) { var d = s.domain(); return timeTicks(d[0], d[1], s.step(n), zone); };
    s.tickFormat = function (n) { var d = s.domain(), st = s.step(n); return function (t) { return formatTick(t, st, zone, d[1] - d[0]); }; };
    s.nice = function () { return s; }; // the time axis keeps the requested range
    s.linearTicks = base;
    s.kind = "time";
    return s;
  }

  // ---------- numbers (§ 7.4) ----------
  var NF = {};
  function nf(digits) { // fixed locale so labels match the tests and the English page text
    if (!NF[digits]) NF[digits] = new Intl.NumberFormat("en-US", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
    return NF[digits];
  }
  function fmtCount(v) { return num(v) ? nf(0).format(Math.round(v)) : "–"; }
  function fmtNum(v) { return num(v) ? nf(Math.abs(v) < 10 ? 2 : Math.abs(v) < 100 ? 1 : 0).format(v) : "–"; }
  function fmtTokens(v) {
    if (!num(v)) return "–";
    var a = Math.abs(v), u = a >= 1e9 ? [1e9, "B"] : a >= 1e6 ? [1e6, "M"] : a >= 1e3 ? [1e3, "k"] : null;
    if (!u) return String(Math.round(v));
    var x = v / u[0];
    return (Math.abs(x) < 100 ? x.toFixed(1).replace(/\.0$/, "") : String(Math.round(x))) + u[1];
  }
  function fmtCost(v) { return !num(v) ? "–" : Math.abs(v) < 100 ? "$" + v.toFixed(2) : "$" + fmtCount(v); }
  function fmtPct(f) { if (!num(f)) return "–"; var p = 100 * f; return (Math.abs(p) < 10 ? p.toFixed(1) : String(Math.round(p))) + " %"; }
  function fmtPace(v) { return num(v) ? v.toFixed(2) + "×" : "–"; }
  function fmtDuration(s) {
    if (!num(s)) return "–";
    s = Math.max(0, Math.round(s));
    if (s < 60) return s + "s";
    if (s < H) return Math.round(s / 60) + "m";
    if (s < D) { var mm = Math.round((s % H) / 60), hh = Math.floor(s / H); if (mm === 60) { hh++; mm = 0; } return hh + "h " + pad(mm) + "m"; }
    var dd = Math.floor(s / D), h2 = Math.round((s % D) / H);
    if (h2 === 24) { dd++; h2 = 0; }
    return dd + "d " + h2 + "h";
  }

  // ---------- colour slots (§ 7.1): by entity, never by rank ----------
  function slotter(n) {
    var max = n || 8, map = {}, used = 0;
    return function (key) {
      if (Object.prototype.hasOwnProperty.call(map, key)) return map[key];
      map[key] = used < max ? ++used : "other";
      return map[key];
    };
  }
  function rungSlot(rung, ladder) { var i = (ladder || LADDER).indexOf(rung); return i >= 0 && i < 8 ? i + 1 : "other"; }
  function slotClass(slot) { return slot === "other" || !slot ? "so" : "s" + slot; }
  var RUNG_EFFORTS = ["low", "medium", "high", "xhigh", "max", "ultra", "minimal"]; // engine/common.py LABEL_EFFORTS
  function rungName(rung) { // "opus-high" → "opus · high"; "codex:gpt-6.2-sol-high" → "codex: gpt-6.2-sol · high" (FEATURES § 6.7)
    var r = String(rung || "unknown rung"), c = r.indexOf(":");
    if (c < 0) return r.replace("-", " · ");
    var rest = r.slice(c + 1), d = rest.lastIndexOf("-");
    return r.slice(0, c) + ": " + (d > 0 && RUNG_EFFORTS.indexOf(rest.slice(d + 1)) >= 0 ? rest.slice(0, d) + " · " + rest.slice(d + 1) : rest);
  }
  function tierRungName(tier, rung) { // FEATURES § 21.6: "t4 · opus · medium" for a tier-tagged step, else rungName
    var t = /^t[1-6]$/.test(String(tier || "")) ? tier + " · " : "";
    return t + (rung ? rungName(rung) : "–");
  }
  function rungAgent(rung) { var r = String(rung || ""), c = r.indexOf(":"); return c > 0 ? r.slice(0, c) : "claude"; }

  // ---------- data helpers ----------
  function nearestIndex(xs, x) {
    var lo = 0, hi = xs.length - 1;
    if (hi < 0) return -1;
    while (hi - lo > 1) { var mid = (lo + hi) >> 1; if (xs[mid] <= x) lo = mid; else hi = mid; }
    return Math.abs(xs[hi] - x) < Math.abs(x - xs[lo]) ? hi : lo;
  }
  function valueAt(points, t) { // cumulative series: the last point at or before t
    var lo = 0, hi = points.length - 1, best = -1;
    while (lo <= hi) { var mid = (lo + hi) >> 1; if (points[mid][0] <= t) { best = mid; lo = mid + 1; } else hi = mid - 1; }
    return best < 0 ? null : points[best][1];
  }
  function unionXs(series) {
    var seen = {}, out = [];
    series.forEach(function (s) { (s.points || []).forEach(function (p) { if (!seen[p[0]]) { seen[p[0]] = 1; out.push(p[0]); } }); });
    return out.sort(function (a, b) { return a - b; });
  }
  function lttb(points, n) { // largest-triangle-three-buckets; client fallback for live-appended runs
    var len = points.length;
    if (n >= len || n < 3) return points.slice();
    var out = [points[0]], every = (len - 2) / (n - 2), a = 0;
    for (var i = 0; i < n - 2; i++) {
      var s0 = Math.floor((i + 1) * every) + 1, s1 = Math.min(Math.floor((i + 2) * every) + 1, len), ax = 0, ay = 0;
      for (var j = s0; j < s1; j++) { ax += points[j][0]; ay += points[j][1]; }
      ax /= (s1 - s0) || 1; ay /= (s1 - s0) || 1;
      var r0 = Math.floor(i * every) + 1, r1 = Math.floor((i + 1) * every) + 1, maxA = -1, pick = r0;
      for (var k = r0; k < r1; k++) {
        var ar = Math.abs((points[a][0] - ax) * (points[k][1] - points[a][1]) - (points[a][0] - points[k][0]) * (ay - points[a][1]));
        if (ar > maxA) { maxA = ar; pick = k; }
      }
      out.push(points[pick]); a = pick;
    }
    out.push(points[len - 1]);
    return out;
  }
  function linePath(points, x, y) {
    var d = "", pen = false;
    points.forEach(function (p) {
      if (!num(p[1])) { pen = false; return; }
      d += (pen ? "L" : "M") + r2(x(p[0])) + "," + r2(y(p[1])); pen = true;
    });
    return d;
  }
  function areaPath(points, x, y, base) {
    var pts = points.filter(function (p) { return num(p[1]); });
    if (!pts.length) return "";
    return linePath(pts, x, y) + "L" + r2(x(pts[pts.length - 1][0])) + "," + r2(base) + "L" + r2(x(pts[0][0])) + "," + r2(base) + "Z";
  }

  // ---------- S009: zoom, projection, waits, step markers (pure) ----------
  function clampDomain(d, full, minSpan) { // keep a zoom inside `full`, at least minSpan wide; shift, do not shrink
    var lo = d[0], hi = d[1], fs = full[1] - full[0], ms = Math.min(minSpan || 0, fs);
    if (hi - lo < ms) { var c = (lo + hi) / 2; lo = c - ms / 2; hi = c + ms / 2; }
    if (hi - lo >= fs) return [full[0], full[1]];
    if (lo < full[0]) { hi += full[0] - lo; lo = full[0]; }
    if (hi > full[1]) { lo -= hi - full[1]; hi = full[1]; }
    return [lo, hi];
  }
  function zoomFromDrag(d, r, px0, px1, minSpan) { // drag from px0 to px1 over range r of domain d → new domain, or null
    if (Math.abs(px1 - px0) < 4) return null;
    var a = Math.max(r[0], Math.min(px0, px1)), b = Math.min(r[1], Math.max(px0, px1)), k = (d[1] - d[0]) / ((r[1] - r[0]) || 1);
    var t0 = d[0] + (a - r[0]) * k, t1 = d[0] + (b - r[0]) * k;
    if (minSpan && t1 - t0 < minSpan) { var c = (t0 + t1) / 2; t0 = c - minSpan / 2; t1 = c + minSpan / 2; }
    return [t0, t1];
  }
  function isZoomed(d, full) { return !!(d && full) && (d[0] > full[0] || d[1] < full[1]); }
  function projPath(p, x, y) {
    if (!p || !p.from || !p.to || !num(p.from[1]) || !num(p.to[1])) return "";
    return "M" + r2(x(p.from[0])) + "," + r2(y(p.from[1])) + "L" + r2(x(p.to[0])) + "," + r2(y(p.to[1]));
  }
  function bandPath(p, x, y) { // triangle: (now, value) → (early, total) → (late, total)
    if (!projPath(p, x, y) || !p.band || !num(p.band.early) || !num(p.band.late)) return "";
    var t0 = p.from[0], e = Math.max(t0, p.band.early), l = Math.max(t0, p.band.late), yt = r2(y(p.to[1]));
    return "M" + r2(x(t0)) + "," + r2(y(p.from[1])) + "L" + r2(x(e)) + "," + yt + "L" + r2(x(l)) + "," + yt + "Z";
  }
  function fullDomain(series, waits) { // every time a series, projection, band edge or wait touches
    var lo = Infinity, hi = -Infinity;
    function take(t) { if (num(t)) { if (t < lo) lo = t; if (t > hi) hi = t; } }
    (series || []).forEach(function (s) {
      (s.points || []).forEach(function (p) { take(p[0]); });
      var p = s.projection;
      if (p) { take(p.from && p.from[0]); take(p.to && p.to[0]); if (p.band) { take(p.band.early); take(p.band.late); } }
    });
    (waits || []).forEach(function (w) { take(w.from); take(w.to); });
    return lo <= hi ? [lo, hi] : null;
  }
  function waitAt(waits, t, now) {
    for (var i = 0; i < (waits || []).length; i++) {
      var w = waits[i], end = num(w.to) ? w.to : num(now) ? now : Infinity;
      if (t >= w.from && t <= end) return w;
    }
    return null;
  }
  var WAIT_NAMES = { usage_wait: "usage limit", env_fault: "environment fault", stopped: "runner stopped", hold: "owner hold",
    window: "outside run window", slot: "waiting for a slot", guard: "guard", blocked: "waiting on blocked steps" };
  function waitLine(w) { var k = WAIT_NAMES[w.kind] || w.kind || "wait"; return "Wait (" + k + ")" + (w.text ? ": " + w.text : ""); }
  function stepLines(st) { // st = [id, title, rung, secs, est_secs, attempts] (CHARTS § 5.1 `steps`)
    if (!st) return [];
    var rung = String(st[2] || ""), cut = rung.lastIndexOf("-");
    var out = [st[0] + (st[1] ? " — " + st[1] : ""), cut > 0 ? rung.slice(0, cut) + " · " + rung.slice(cut + 1) : rung || "–",
      "time " + fmtDuration(st[3]) + " · expected " + fmtDuration(st[4])];
    if (st[5] > 1) out.push(st[5] + " attempts");
    return out;
  }
  function needsExact(series, d, full) {
    return isZoomed(d, full) && (series || []).some(function (s) { return s.exact === false; });
  }

  // ---------- S010: bar, donut and bullet pure parts ----------
  function stackOffsets(rows, normalize) { // rows: [[v per series]] → [[[y0, y1] per series]]; junk and negatives → 0
    return (rows || []).map(function (vals) {
      var vs = (vals || []).map(function (v) { return num(v) && v > 0 ? v : 0; }), tot = 0, acc = 0;
      vs.forEach(function (v) { tot += v; });
      return vs.map(function (v) {
        var a = acc; acc += v;
        return normalize ? (tot ? [clean(a / tot), clean(acc / tot)] : [0, 0]) : [clean(a), clean(acc)];
      });
    });
  }
  function arcPt(cx, cy, r, a) { return r2(cx + r * Math.sin(a)) + "," + r2(cy - r * Math.cos(a)); } // 0 = 12 o'clock, clockwise
  function arcPath(cx, cy, r0, r1, a0, a1) { // annular sector (r0 = 0: wedge)
    var span = a1 - a0;
    if (span >= 2 * Math.PI - 1e-9) { // full ring: two halves (a single arc cannot close on itself)
      var m = a0 + Math.PI, o = "M" + arcPt(cx, cy, r1, a0) + "A" + r1 + "," + r1 + " 0 1 1 " + arcPt(cx, cy, r1, m) +
        "A" + r1 + "," + r1 + " 0 1 1 " + arcPt(cx, cy, r1, a0) + "Z";
      if (r0 > 0) o += "M" + arcPt(cx, cy, r0, a0) + "A" + r0 + "," + r0 + " 0 1 0 " + arcPt(cx, cy, r0, m) +
        "A" + r0 + "," + r0 + " 0 1 0 " + arcPt(cx, cy, r0, a0) + "Z";
      return o;
    }
    var large = span > Math.PI ? 1 : 0;
    var p = "M" + arcPt(cx, cy, r1, a0) + "A" + r1 + "," + r1 + " 0 " + large + " 1 " + arcPt(cx, cy, r1, a1);
    if (r0 > 0) p += "L" + arcPt(cx, cy, r0, a1) + "A" + r0 + "," + r0 + " 0 " + large + " 0 " + arcPt(cx, cy, r0, a0);
    else p += "L" + r2(cx) + "," + r2(cy);
    return p + "Z";
  }
  function foldSlices(slices, minFrac, maxN) { // § 7.3 donut: < minFrac (3 %) and beyond maxN slots fold into "other"
    minFrac = minFrac === undefined ? 0.03 : minFrac; maxN = maxN || 8;
    var ok = (slices || []).filter(function (s) { return s && num(s.value) && s.value > 0; }), total = 0;
    ok.forEach(function (s) { total += s.value; });
    var sorted = ok.slice().sort(function (a, b) { return b.value - a.value; }), kept = [], rest = [];
    sorted.forEach(function (s) { (s.value / total >= minFrac && kept.length < maxN ? kept : rest).push(s); });
    if (rest.length === 1 && kept.length < maxN) { kept.push(rest.pop()); }
    else if (rest.length && kept.length >= maxN) rest.unshift(kept.pop());
    if (rest.length) {
      var v = 0; rest.forEach(function (s) { v += s.value; });
      kept.push({ key: "other", name: "Other", value: clean(v), slot: "other", folded: rest });
    }
    return { slices: kept, total: clean(total) };
  }
  function pieAngles(values) {
    var tot = 0, acc = 0;
    values.forEach(function (v) { tot += v; });
    return values.map(function (v) { var a = acc; acc += v; return tot ? [a / tot * 2 * Math.PI, acc / tot * 2 * Math.PI] : [0, 0]; });
  }
  function bulletScale(o) { // {value, expected, ranges: ascending thresholds, max} → {max, over, bands: [[lo, hi]]}
    var rs = (o.ranges || []).filter(num), max = o.max;
    if (!num(max) || max <= 0) {
      max = Math.max(0, num(o.value) ? o.value : 0, num(o.expected) ? o.expected : 0, rs.length ? rs[rs.length - 1] : 0);
      if (!(max > 0)) max = 1;
    }
    var bands = rs.map(function (r, i) { return [i ? rs[i - 1] : 0, r]; });
    return { max: max, over: num(o.expected) && num(o.value) && o.value > o.expected, bands: bands };
  }
  function gaugeAngle(frac) { return -Math.PI / 2 + Math.min(1, Math.max(0, num(frac) ? frac : 0)) * Math.PI; }
  function labelFits(text, space, px) { return String(text).length * (px || 11) * 0.6 + 6 <= space; }
  function barPath(x, y, w, h, r, end) { // 4 px rounded data end, square at the baseline (§ 7.3)
    var P = function () { return Array.prototype.map.call(arguments, function (v) { return r2(v); }).join(","); };
    if (end === "top") {
      r = Math.max(0, Math.min(r, w / 2, h));
      return "M" + P(x, y + h) + "V" + r2(y + r) + "Q" + P(x, y) + " " + P(x + r, y) + "H" + r2(x + w - r) +
        "Q" + P(x + w, y) + " " + P(x + w, y + r) + "V" + r2(y + h) + "Z";
    }
    if (end === "right") {
      r = Math.max(0, Math.min(r, h / 2, w));
      return "M" + P(x, y) + "H" + r2(x + w - r) + "Q" + P(x + w, y) + " " + P(x + w, y + r) + "V" + r2(y + h - r) +
        "Q" + P(x + w, y + h) + " " + P(x + w - r, y + h) + "H" + r2(x) + "Z";
    }
    return "M" + P(x, y) + "H" + r2(x + w) + "V" + r2(y + h) + "H" + r2(x) + "Z";
  }
  function inkFor(color) { // label ink inside a mark of this colour: "dark" or "light" (WCAG relative luminance)
    var c = String(color || "").trim(), rgb = null, m;
    if ((m = /^#([0-9a-f]{6})$/i.exec(c))) rgb = [0, 2, 4].map(function (i) { return parseInt(m[1].substr(i, 2), 16); });
    else if ((m = /^#([0-9a-f]{3})$/i.exec(c))) rgb = [0, 1, 2].map(function (i) { return parseInt(m[1][i] + m[1][i], 16); });
    else if ((m = /^rgba?\(([^)]+)\)/i.exec(c))) rgb = m[1].split(/[ ,/]+/).slice(0, 3).map(Number);
    if (!rgb || rgb.some(function (v) { return !num(v); })) return "dark";
    var L = rgb.map(function (v) { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * L[0] + 0.7152 * L[1] + 0.0722 * L[2] > 0.3 ? "dark" : "light";
  }

  // ---------- S011 pure parts: histogram bins, lane packing, sequential scale, markers, heatmap zone, Gantt ----------
  function binCounts(values, edges) { // [edge_i, edge_i+1); a null last edge = ∞ (CHARTS § 3.1)
    var n = Math.max(0, (edges || []).length - 1), out = [];
    for (var i = 0; i < n; i++) out.push(0);
    (values || []).forEach(function (v) {
      if (!num(v)) return;
      for (var k = 0; k < n; k++) {
        var hi = edges[k + 1];
        if (v >= edges[k] && (hi === null || hi === undefined || v < hi)) { out[k]++; return; }
      }
    });
    return out;
  }
  function binLabel(edges, i) {
    var hi = edges[i + 1];
    return hi === null || hi === undefined ? edges[i] + "+" : edges[i] + "–" + hi;
  }
  function packLanes(items, now) { // [[start, end|null]] → {row: [sub-row per item, input order], rows}; greedy by start
    var order = (items || []).map(function (it, i) { return i; }), ends = [], row = [];
    var endOf = function (it) { return num(it[1]) ? it[1] : num(now) ? now : Infinity; };
    order.sort(function (a, b) { return items[a][0] - items[b][0] || a - b; });
    order.forEach(function (i) {
      var s = items[i][0], r = 0;
      while (r < ends.length && ends[r] > s) r++;
      ends[r] = Math.max(endOf(items[i]), s);
      row[i] = r;
    });
    return { row: row, rows: Math.max(1, ends.length) };
  }
  // Parallel mode (FEATURES § 5.7): items [[start, end|null, worker|null]]; an attempt with a worker sits on that
  // worker's own sub-row (one lane per worker, `workers` in order), the others pack greedily as packLanes does.
  function packWorkerLanes(items, workers, now) {
    items = items || []; workers = workers || [];
    var plain = [], idx = [];
    items.forEach(function (it, i) { if (!(it[2] && workers.indexOf(it[2]) >= 0)) { plain.push(it); idx.push(i); } });
    var p = packLanes(plain, now), row = [], rows = p.rows;
    idx.forEach(function (i, k) { row[i] = p.row[k]; });
    items.forEach(function (it, i) {
      if (row[i] === undefined) { row[i] = workers.indexOf(it[2]); rows = Math.max(rows, row[i] + 1); }
    });
    return { row: row, rows: Math.max(1, rows) };
  }
  function seqScale(values, n) { // § 7.2: n (5) steps by quantiles of the non-zero values, ties merged; 0 → step 0
    n = n || 5;
    var v = (values || []).filter(function (x) { return num(x) && x > 0; }).sort(function (a, b) { return a - b; }), his = [];
    for (var q = 1; q <= n && v.length; q++) {
      var hi = v[Math.max(0, Math.ceil(q / n * v.length) - 1)];
      if (!his.length || hi > his[his.length - 1]) his.push(hi);
    }
    var k = his.length, steps = his.map(function (hi, i) {
      var lo = i ? v.filter(function (x) { return x > his[i - 1]; })[0] : v[0];
      return { lo: lo, hi: hi, cls: k === 1 ? Math.ceil(n / 2) : Math.round(1 + i * (n - 1) / (k - 1)), label: lo === hi ? fmtCount(lo) : fmtCount(lo) + "–" + fmtCount(hi) };
    });
    return {
      steps: steps,
      step: function (x) {
        if (!num(x) || x <= 0 || !k) return 0;
        for (var i = 0; i < k; i++) if (x <= steps[i].hi) return steps[i].cls;
        return steps[k - 1].cls;
      }
    };
  }
  var MARKERS = ["circle", "square", "triangle", "diamond", "triangle-down", "plus", "cross", "star"];
  function markerPath(shape, cx, cy, r) { // § 7.3 rung marker shapes; "ring" (other) is a circle drawn hollow by CSS
    var p = function (x, y) { return r2(cx + x) + "," + r2(cy + y); }, k = r * 0.38, s;
    switch (shape) {
      case "square": s = r; return "M" + p(-s, -s) + "H" + r2(cx + s) + "V" + r2(cy + s) + "H" + r2(cx - s) + "Z";
      case "triangle": return "M" + p(0, -r * 1.1) + "L" + p(r, r * 0.8) + "L" + p(-r, r * 0.8) + "Z";
      case "triangle-down": return "M" + p(0, r * 1.1) + "L" + p(r, -r * 0.8) + "L" + p(-r, -r * 0.8) + "Z";
      case "diamond": return "M" + p(0, -r * 1.2) + "L" + p(r * 1.2, 0) + "L" + p(0, r * 1.2) + "L" + p(-r * 1.2, 0) + "Z";
      case "plus": return "M" + p(-k, -r) + "H" + r2(cx + k) + "V" + r2(cy - k) + "H" + r2(cx + r) + "V" + r2(cy + k) + "H" + r2(cx + k) +
        "V" + r2(cy + r) + "H" + r2(cx - k) + "V" + r2(cy + k) + "H" + r2(cx - r) + "V" + r2(cy - k) + "H" + r2(cx - k) + "Z";
      case "cross": var d = r * 0.75, e = k * 0.75;
        return "M" + p(-d - e, -d + e) + "L" + p(-d + e, -d - e) + "L" + p(0, -2 * e) + "L" + p(d - e, -d - e) + "L" + p(d + e, -d + e) +
          "L" + p(2 * e, 0) + "L" + p(d + e, d - e) + "L" + p(d - e, d + e) + "L" + p(0, 2 * e) + "L" + p(-d + e, d + e) + "L" + p(-d - e, d - e) + "L" + p(-2 * e, 0) + "Z";
      case "star": var pts = [];
        for (var i = 0; i < 10; i++) { var a = i * Math.PI / 5, rr = i % 2 ? r * 0.5 : r * 1.2; pts.push(p(rr * Math.sin(a), -rr * Math.cos(a))); }
        return "M" + pts.join("L") + "Z";
      default: s = shape === "circle" ? r : r * 0.85; // circle; ring (other)
        return "M" + p(-s, 0) + "A" + r2(s) + "," + r2(s) + " 0 1,0 " + p(s, 0) + "A" + r2(s) + "," + r2(s) + " 0 1,0 " + p(-s, 0) + "Z";
    }
  }
  function rungMarker(rung, ladder) { var s = rungSlot(rung, ladder); return s === "other" ? "ring" : MARKERS[s - 1]; }
  function shiftCells(cells, tz) { // [[UTC day start, UTC hour, n]] → the zone's [day, hour, n] (§ 3.1: whole hours), merged, sorted
    var sh = Math.round((+tz || 0) / 60) * H1, acc = {}, keys = [];
    (cells || []).forEach(function (c) {
      var t = c[0] + c[1] * H1 + sh, day = Math.floor(t / 86400) * 86400, hr = Math.round((t - day) / H1), key = day + ":" + hr;
      if (!(key in acc)) { acc[key] = [day, hr, 0]; keys.push(key); }
      acc[key][2] += +c[2] || 0;
    });
    return keys.map(function (k) { return acc[k]; }).sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
  }
  var H1 = 3600;
  var OUTCOMES = { done: ["✓", "done", "ok"], done_orphan: ["✓", "done", "ok"], running: ["▶", "running", "run"],
    env_fault: ["⏸", "waited", "warn"], limit: ["⏸", "waited", "warn"], limit_fable: ["⏸", "waited", "warn"], waiting: ["⏸", "waited", "warn"],
    usage_wait: ["⏸", "waited", "warn"], failed: ["✕", "failed", "bad"], killed: ["✕", "killed", "bad"], stuck: ["✕", "stuck", "bad"],
    blocked: ["✕", "blocked", "bad"], deferred: ["✕", "deferred", "bad"], incomplete: ["↻", "retry", "warn"], continue: ["↻", "continued", "warn"],
    handoff: ["↻", "retry", "warn"], no_progress: ["↻", "retry", "warn"], projected: ["◇", "projected", ""] };
  function ganttOutcome(o) {
    var m = OUTCOMES[o];
    return m ? { glyph: m[0], word: m[1], cls: m[2] } : { glyph: "?", word: o ? String(o) : "unknown", cls: "" };
  }
  function ganttFlags(attempts) { // per attempt {retry, escalated}: an earlier attempt of the same step, on another rung
    var last = {};
    return (attempts || []).map(function (a) {
      var prev = last[a[6]], f = { retry: !!prev || (+a[5] || 1) > 1, escalated: !!prev && prev[3] !== a[3] };
      last[a[6]] = a;
      return f;
    });
  }

  // ---------- S012: chart frame, pure parts (numbers state, CSV, export names, computed colours) ----------
  function numbersGet(store, id) { try { return store.getItem("loopster.numbers." + id) === "1"; } catch (e) { return false; } }
  function numbersSet(store, id, on) { try { store.setItem("loopster.numbers." + id, on ? "1" : "0"); } catch (e) { /* not remembered */ } }
  function csvCell(v) {
    var s = v === null || v === undefined ? "" : String(v);
    if (/^[=+\-@\t\r]/.test(s) && !isFinite(Number(s))) s = "'" + s; // a spreadsheet must not run it as a formula
    return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  function csvText(rows) { return (rows || []).map(function (r) { return r.map(csvCell).join(",") + "\r\n"; }).join(""); }
  function exportName(title, ext) {
    return (String(title || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "chart") + "." + ext;
  }
  var INLINE = ["fill", "fill-opacity", "stroke", "stroke-opacity", "stroke-width", "stroke-dasharray", "stroke-linecap",
    "stroke-linejoin", "opacity", "visibility", "font-family", "font-size", "font-weight"];
  function inlineStyles(src, copy, styleOf, child) { // computed style of `src` → presentation attributes on its clone
    var cs = styleOf(src);
    INLINE.forEach(function (p) { var v = cs.getPropertyValue(p); if (v) copy.setAttribute(p, v); });
    if (child && cs.getPropertyValue("display") === "none") copy.setAttribute("display", "none"); // not the root: it may sit behind the numbers toggle
    for (var i = 0; i < src.children.length; i++) inlineStyles(src.children[i], copy.children[i], styleOf, true);
  }

  // Legend rows for an exported SVG (the page legend is HTML, outside the <svg>): items [{text, …}] → {items with x, y
  // (row centre), height}. 11 px text ≈ 6.5 px a character; swatch 14 px, gap 6 px, 14 px between entries, rows 18 px.
  function legendLayout(items, width, charW) {
    var pad = 8, rowH = 18, cw = charW || 6.5, x = pad, row = 0, out = [];
    (items || []).forEach(function (it) {
      var w = 14 + 6 + Math.ceil(String(it.text).length * cw);
      if (x > pad && x + w > width - pad) { x = pad; row++; }
      var o = {}, k;
      for (k in it) o[k] = it[k];
      o.x = x; o.y = pad + row * rowH + rowH / 2;
      out.push(o);
      x += w + 14;
    });
    return { items: out, height: out.length ? pad * 2 + (row + 1) * rowH : 0 };
  }

  // Completion by time, for the "%" column of the phases, topics and steps table.
  // A step weighs max(expected, actual) seconds. Done counts its whole weight, running counts the time so far
  // (at most 99 % of its weight, so only a finished step shows 100 %), pending and deferred count nothing.
  // A parent's % = done work ÷ weight of every step below it, so it moves whenever a child finishes or runs.
  function workOf(state, est, actual) {
    var e = isFinite(est) && est > 0 ? +est : 0, a = isFinite(actual) && actual > 0 ? +actual : 0;
    var w = Math.max(e, a);
    return { w: w, d: state === "done" ? w : state === "running" ? Math.min(a, 0.99 * w) : 0, done: state === "done" };
  }
  // Steps with neither expected nor actual time (old programs without metrics) take the mean weight of the
  // others in the list (1 s when none has one), so they still count. Mutates and returns the list.
  function workFill(items) {
    var n = 0, sum = 0;
    items.forEach(function (x) { if (x.w > 0) { n++; sum += x.w; } });
    var fill = n ? sum / n : 1;
    items.forEach(function (x) { if (!(x.w > 0)) { x.w = fill; x.d = x.done ? fill : 0; x.filled = true; } });
    return items;
  }
  function workSum(items) {
    var g = { w: 0, d: 0 };
    (items || []).forEach(function (x) { g.w += x.w || 0; g.d += x.d || 0; });
    return g;
  }
  function workFrac(g) { return g && g.w > 0 ? Math.min(1, Math.max(0, g.d / g.w)) : null; }

  // A step ticked in TASKS.md while its worker is still the runner's current step: the
  // worker ticks first, then may still verify, write PROGRESS and commit for minutes. Until the worker exits
  // the step is "finishing": counted as running (its clock goes on, it is not yet a finished step).
  function stepFinishing(state, id, progSlug, progState, cur, snapProgram) {
    return state === "done" && progState === "active" && !!cur && !!cur.started && cur.id === id &&
      (!snapProgram || snapProgram === progSlug);
  }

  // Reading and working time (FEATURES § 17.4–17.5): level fields add up, ratios come from the sums.
  var RW_SUMS = ["read_secs", "work_secs", "read_tokens", "work_tokens", "orient_secs", "orient_tokens", "read_turns", "work_turns"];
  var RW_COUNTS = ["attempts", "rw_attempts", "rw_timed", "rw_pending"];
  function rwInt(v) { return typeof v === "number" && isFinite(v) ? v : null; }
  function rwRatios(l) {
    [["read_pct_time", "read_secs", "work_secs"], ["read_pct_tokens", "read_tokens", "work_tokens"]].forEach(function (k) {
      var x = l[k[1]], y = l[k[2]];
      l[k[0]] = x !== null && y !== null && x + y > 0 ? x / (x + y) : null;
    });
    return l;
  }
  function rwMerge(levels) { // one level from several (topic from steps, build from programs)
    var l = {};
    RW_SUMS.forEach(function (k) { l[k] = null; });
    RW_COUNTS.forEach(function (k) { l[k] = 0; });
    (levels || []).forEach(function (x) {
      if (!x || typeof x !== "object") return;
      RW_SUMS.forEach(function (k) { var v = rwInt(x[k]); if (v !== null) l[k] = (l[k] || 0) + v; });
      RW_COUNTS.forEach(function (k) { l[k] += rwInt(x[k]) || 0; });
    });
    return rwRatios(l);
  }
  // One cell of the table: {text, title}. kind "time" | "tokens" | "pct"; fmt formats a time or token value.
  // "" without attempts, "…" while attempts wait for the server, "n/a" without data, a trailing "*" when partial.
  function rwCell(l, field, kind, fmt) {
    if (!l || !l.attempts) return { text: "", title: "" };
    var have = kind === "time" ? l.rw_timed || 0 : l.rw_attempts || 0, miss = l.attempts - have - (l.rw_pending || 0);
    var why = miss > 0 ? miss + " of " + l.attempts + " attempts have no transcript" : "";
    if (l.rw_pending) return { text: "…", title: l.rw_pending + " of " + l.attempts + " attempts not read yet" };
    var v = kind === "pct" ? null : l[field];
    if (kind === "pct") {
      var t = l.read_pct_time, k = l.read_pct_tokens;
      if (t === null && k === null) return { text: "n/a", title: "no transcript: the attempts' session transcripts are gone" };
      var p = function (x) { return x === null ? "n/a" : String(Math.round(100 * x)); };
      return { text: p(t) + " · " + p(k) + ((l.rw_timed || 0) < l.attempts ? "*" : ""),
        title: "reading share by time " + (t === null ? "n/a" : (100 * t).toFixed(1) + "%") + " · by tokens " +
          (k === null ? "n/a" : (100 * k).toFixed(1) + "%") + (why ? "; " + why : "") };
    }
    if (v === null || v === undefined) return { text: "n/a", title: "no transcript: the attempts' session transcripts are gone" };
    var turns = field.indexOf("read") === 0 ? l.read_turns : field.indexOf("work") === 0 ? l.work_turns : null;
    return { text: fmt(v) + (have < l.attempts ? "*" : ""),
      title: (kind === "time" ? v + " s" : v + " tokens") + (turns !== null && turns !== undefined ? " · " + turns + " turns" : "") +
        (why ? "; " + why + " (the sum covers the others)" : "") };
  }
  // Column picker state (localStorage loopster.treecols): {key: false} for hidden columns; junk = all shown.
  function colsParse(raw, keys) {
    var o = null, out = {};
    try { o = JSON.parse(raw || "null"); } catch (e) { o = null; }
    (keys || []).forEach(function (k) { out[k] = !(o && typeof o === "object" && !Array.isArray(o) && o[k] === false); });
    return out;
  }

  // ---------- provider badges (FEATURES § 23, 4.10 S023): pure helpers ----------
  // The names come from the snapshot's provider_names ({id: {short, name, slot}}); only the slot rule lives here, the
  // JS twin of attempts.provider_slot (fixed slots for the seven known ids, else FNV-1a 32 of the UTF-8 bytes mod 8).
  var PROV_FIXED = { claude: 0, openrouter: 1, qwen: 2, google: 4, deepseek: 5, openai: 6, local: 7 };
  var PROV_ORDER = ["claude", "openai", "google", "qwen", "deepseek", "openrouter", "local"]; // § 23.2 table order
  function fnv1a(s) {
    var b = unescape(encodeURIComponent(String(s || ""))), h = 0x811c9dc5;
    for (var i = 0; i < b.length; i++) { h ^= b.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    return h >>> 0;
  }
  function provSlot(id) {
    id = String(id || "");
    return Object.prototype.hasOwnProperty.call(PROV_FIXED, id) ? PROV_FIXED[id] : fnv1a(id) % 8;
  }
  function provInfo(id, names, maker) { // {id, short, name, slot}: the snapshot's record, else the id itself
    var r = names && typeof names === "object" && names[id] && typeof names[id] === "object" ? names[id] : {};
    var mk = maker ? " · " + String(maker) : ""; // 4.11: "OpenRouter · Anthropic" (the slot stays the billing provider's)
    return { id: String(id || ""), short: String(r.short || id || "") + mk, name: String(r.name || r.short || id || "") + mk,
      slot: typeof r.slot === "number" && r.slot >= 0 && r.slot < 8 ? r.slot : provSlot(id) };
  }
  function provList(step) { return step && Array.isArray(step.providers) ? step.providers.filter(function (a) { return a && typeof a === "object"; }) : []; }
  function provOthers(step) { // other distinct providers among the step's attempts (the "+n")
    var seen = {}, n = 0, own = step && step.provider;
    provList(step).forEach(function (a) { var p = a.provider; if (p && p !== own && !seen[p]) { seen[p] = 1; n++; } });
    return n;
  }
  var PROV_OUTCOMES = { done: "done", limit: "usage limit", usage_limit: "usage limit", no_progress: "no progress", running: "running",
    failed: "failed", incomplete: "incomplete", stuck: "stuck", env_fault: "environment fault", timeout: "timed out", killed: "stopped" };
  function provOutcome(w) { w = String(w || ""); return PROV_OUTCOMES[w] || w.replace(/_/g, " "); }
  function provText(step, names) { // "OpenAI", "OpenAI +1"; "" without an attempt
    if (!step || !step.provider) return "";
    var n = provOthers(step);
    return provInfo(step.provider, names, step.maker).short + (n ? " +" + n : "");
  }
  function provTip(step, names, state) { // the tooltip lines (§ 23.2)
    if (!step || !step.provider) return [];
    var nm = provInfo(step.provider, names, step.maker).name;
    var head = state === "running" || state === "finishing" ? "Running on " : state === "done" ? "Finished by " : "Last attempt on ";
    return [head + nm].concat(provList(step).map(function (a, i) {
      var parts = [a.agent, a.model, a.effort, a.account].filter(function (x) { return x !== null && x !== undefined && x !== ""; });
      return "#" + (a.n || i + 1) + " " + parts.join(" · ") + (a.outcome ? " — " + provOutcome(a.outcome) : "");
    }));
  }
  function provAria(step, names) {
    if (!step || !step.provider) return "";
    var n = provOthers(step);
    return "Provider: " + provInfo(step.provider, names, step.maker).name + (n ? ", and " + n + " other provider" + (n > 1 ? "s" : "") : "");
  }
  function provShow(snap) { return !!(snap && snap.show_provider_badges === true); }
  function provLegend(ids, names) { // [{id, short, name, slot, n}] for a list of provider ids (one per step), § 23.2 order, then by id
    var count = {};
    (ids || []).forEach(function (p) { if (p) count[p] = (count[p] || 0) + 1; });
    return Object.keys(count).sort(function (a, b) {
      var i = PROV_ORDER.indexOf(a), j = PROV_ORDER.indexOf(b);
      return (i < 0 ? 99 : i) - (j < 0 ? 99 : j) || (a < b ? -1 : a > b ? 1 : 0);
    }).map(function (p) { var r = provInfo(p, names); r.n = count[p]; return r; });
  }
  function provOfAttempt(step, n, rung) { // the provider of attempt N of a step (Timeline bars); the step's own without a match
    // RUNG (the bar's "agent:model-effort", plain for Claude) picks the record of that agent first: a usage-limit
    // fallback keeps the attempt number, so attempt N can be two records on two agents
    var list = provList(step), ag = rung ? (String(rung).indexOf(":") > 0 ? String(rung).split(":")[0] : "claude") : "";
    var hit = (ag && list.filter(function (a) { return a.agent === ag; })[0]) || list.filter(function (a) { return a.n === n; })[0];
    return (hit && hit.provider) || (step && step.provider) || "";
  }

  var api = {
    provSlot: provSlot, provInfo: provInfo, provOthers: provOthers, provOutcome: provOutcome, provText: provText, provTip: provTip,
    provAria: provAria, provShow: provShow, provLegend: provLegend, provOfAttempt: provOfAttempt, fnv1a: fnv1a, PROV_ORDER: PROV_ORDER,
    rwMerge: rwMerge, rwCell: rwCell, colsParse: colsParse,
    stepFinishing: stepFinishing,
    workOf: workOf, workFill: workFill, workSum: workSum, workFrac: workFrac,
    legendLayout: legendLayout, resizeAction: resizeAction,
    numbersGet: numbersGet, numbersSet: numbersSet, csvText: csvText, exportName: exportName, inlineStyles: inlineStyles,
    binCounts: binCounts, binLabel: binLabel, packLanes: packLanes, packWorkerLanes: packWorkerLanes, seqScale: seqScale, MARKERS: MARKERS, markerPath: markerPath,
    rungMarker: rungMarker, shiftCells: shiftCells, ganttOutcome: ganttOutcome, ganttFlags: ganttFlags,
    stackOffsets:stackOffsets, arcPath: arcPath, foldSlices: foldSlices, pieAngles: pieAngles, bulletScale: bulletScale,
    gaugeAngle: gaugeAngle, labelFits: labelFits, barPath: barPath, inkFor: inkFor,
    clampDomain: clampDomain, zoomFromDrag: zoomFromDrag, isZoomed: isZoomed, projPath: projPath, bandPath: bandPath,
    fullDomain: fullDomain, waitAt: waitAt, waitLine: waitLine, stepLines: stepLines, needsExact: needsExact,
    LADDER: LADDER, scaleLinear: scaleLinear, scaleLog: scaleLog, scaleTime: scaleTime, scaleBand: scaleBand,
    niceStep: niceStep, linearTicks: linearTicks, timeStep: timeStep, timeTicks: timeTicks, formatTick: formatTick,
    formatTime: formatTime, tzLabel: tzLabel, fmtCount: fmtCount, fmtNum: fmtNum, fmtTokens: fmtTokens, fmtCost: fmtCost,
    fmtPct: fmtPct, fmtPace: fmtPace, fmtDuration: fmtDuration, slotter: slotter, rungSlot: rungSlot, slotClass: slotClass,
    rungName: rungName, rungAgent: rungAgent, tierRungName: tierRungName,
    nearestIndex: nearestIndex, valueAt: valueAt, unionXs: unionXs, lttb: lttb, linePath: linePath, areaPath: areaPath
  };
  // ---------- chart groups (OWNER-UX § 3, 4.4 S001) ----------
  // One Charts panel holds every chart, in these groups and this order. A slot fixes one chart's place in its
  // group: "pg" = the progress graph, "ov-<id>" = an overview chart, "det-<id>" = a chart drawn from the
  // Details data. Each group follows its view chip (body.hide-<chip>); a slot can follow its own chip.
  var CHART_GROUPS = [
    { id: "progress", title: "Progress", chip: "", slots: ["pg", "ov-burndown", "ov-burnup", "ov-completion"] },
    { id: "time", title: "Time", chip: "time", slots: ["det-done", "det-avg", "det-remaining", "det-current", "ov-pace-time", "ov-pace", "ov-phases"] },
    { id: "tokens", title: "Tokens and usage", chip: "tokens", slots: ["det-tokens", "ov-tokens-hour", "ov-cost"] },
    { id: "models", title: "Models", chip: "models", slots: ["det-providers", "det-models", "det-people", "det-rungs", "ov-mix", "ov-mix-time"] },
    { id: "quality", title: "Quality", chip: "quality", slots: ["det-quality", "det-trial", "det-verify"], chips: { "det-trial": "trial" } },
    { id: "timeline", title: "Timeline", chip: "timeline", slots: [], dom: "timeline" },
    { id: "activity", title: "Activity", chip: "activity", slots: [], dom: "activity" }
  ];
  function chartGroupOf(slot) {
    for (var i = 0; i < CHART_GROUPS.length; i++) if (CHART_GROUPS[i].slots.indexOf(slot) >= 0) return CHART_GROUPS[i].id;
    return null;
  }
  function chartGroupDom(g) { return g.dom || "cg-" + g.id; }
  function chartSlotChip(slot) { // the chip that hides this slot: its own, else its group's
    for (var i = 0; i < CHART_GROUPS.length; i++) {
      var g = CHART_GROUPS[i];
      if (g.slots.indexOf(slot) >= 0) return (g.chips && g.chips[slot]) || g.chip;
    }
    return "";
  }
  // Verify results (OWNER-UX § 3 "new"): runner verification marks of the done steps (✓ pass, ✗ fail, ! error,
  // ? unchecked; one per verified attempt) counted per rung; [] when no step carries a mark (chart not drawn).
  function verifyByRung(steps) {
    var by = {}, order = [];
    (steps || []).forEach(function (s) {
      var marks = String((s && s.verify) || "");
      if (!marks) return;
      var k = (s && s.rung) || "unknown";
      if (!by[k]) { by[k] = { rung: k, passed: 0, reopened: 0, unchecked: 0 }; order.push(k); }
      Array.prototype.forEach.call(marks, function (m) {
        if (m === "✓") by[k].passed++;
        else if (m === "✗" || m === "!") by[k].reopened++;
        else if (m === "?") by[k].unchecked++;
      });
    });
    return order.map(function (k) { return by[k]; });
  }
  api.CHART_GROUPS = CHART_GROUPS; api.chartGroupOf = chartGroupOf; api.chartGroupDom = chartGroupDom;
  api.chartSlotChip = chartSlotChip; api.verifyByRung = verifyByRung;

  if (!root || !root.document) return api; // Node: pure functions only

  // ================= DOM part (browser only) =================
  var doc = root.document, SVGNS = "http://www.w3.org/2000/svg", uid = 0;
  function svg(tag, attrs, cls, text) {
    var e = doc.createElementNS(SVGNS, tag), k;
    for (k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) e.setAttribute(k, String(attrs[k]));
    if (cls) e.setAttribute("class", cls);
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function el(tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }

  // ---------- theme: colours from the CSS tokens (§ 6.3) ----------
  var TOKENS = ["bg", "surface", "text", "muted", "border", "accent", "ok", "warn", "bad", "run", "chart-other",
    "chart-grid", "chart-axis", "chart-wait"];
  for (var ti = 1; ti <= 8; ti++) TOKENS.push("chart-" + ti);
  for (ti = 1; ti <= 5; ti++) TOKENS.push("seq-" + ti);
  var colorCache = null, liveCharts = [], themeHooked = false;
  function colors() {
    if (colorCache) return colorCache;
    var cs = root.getComputedStyle(doc.documentElement), out = {};
    TOKENS.forEach(function (t) { out[t] = cs.getPropertyValue("--" + t).trim(); });
    colorCache = out;
    return out;
  }
  function hookTheme() { // view.js fires loopster:view on a theme change (View menu or the OS, OWNER-UX § 5)
    if (themeHooked || !root.addEventListener) return;
    themeHooked = true;
    var fn = function () { colorCache = null; liveCharts.slice().forEach(function (h) { h.redraw(); }); };
    if (root.LoopView) { root.addEventListener("loopster:view", fn); return; }
    if (!root.matchMedia) return;
    var mq = root.matchMedia("(prefers-color-scheme: dark)");
    if (mq.addEventListener) mq.addEventListener("change", fn); else if (mq.addListener) mq.addListener(fn);
  }

  // ---------- shared tooltip (one per page, text only) ----------
  var tipEl = null;
  function tooltip(lines, clientX, clientY) {
    if (!tipEl) { tipEl = el("div", "lc-tip"); tipEl.setAttribute("role", "tooltip"); tipEl.id = "lc-tip"; tipEl.hidden = true; doc.body.appendChild(tipEl); }
    if (!lines) { tipEl.hidden = true; return tipEl; }
    while (tipEl.firstChild) tipEl.removeChild(tipEl.firstChild);
    lines.forEach(function (l, i) { tipEl.appendChild(el("div", i === 0 ? "lc-tip-head" : null, l)); });
    tipEl.hidden = false;
    var vw = root.innerWidth || 1024, vh = root.innerHeight || 768, w = tipEl.offsetWidth, h = tipEl.offsetHeight;
    var x = clientX + 14, y = clientY + 14;
    if (x + w > vw - 4) x = Math.max(4, clientX - w - 14);
    if (y + h > vh - 4) y = Math.max(4, clientY - h - 14);
    tipEl.style.left = x + "px"; tipEl.style.top = y + "px"; // CSSOM, allowed under the CSP
    return tipEl;
  }

  // ---------- frame, axes, grid ----------
  // What a chart does when the browser reports its width (w; 0 = not shown) against the width it was drawn at.
  // The first report comes once the page is laid out, before it is painted: a chart drawn before the cards beside it
  // were added (a grid that re-flows, e.g. the panel charts) is redrawn at once, so it never shows at the wrong width
  // for a moment (the flicker owners saw on every live update, 2026-12-08). Later changes (a window resize) wait 150 ms.
  function resizeAction(first, w, lastW) { return !w || w === lastW ? "none" : first ? "now" : "later"; }
  function frame(container, opts) {
    opts = opts || {};
    var id = "lc" + (++uid), wrap = el("div", "lc");
    var legend = el("div", "lc-legend");
    var s = svg("svg", { role: "img", tabindex: 0, "aria-label": opts.label || "Chart", "aria-describedby": id + "-sum" }, "chart-svg lc-svg");
    var sum = el("p", "sr-only", opts.label || "Chart"); sum.id = id + "-sum";
    var live = el("div", "sr-only"); live.setAttribute("aria-live", "polite");
    var table = el("table", "sr-only");
    wrap.appendChild(legend); wrap.appendChild(s); wrap.appendChild(sum); wrap.appendChild(live); wrap.appendChild(table);
    container.appendChild(wrap);
    var f = { id: id, wrap: wrap, svg: s, legend: legend, summary: sum, live: live, table: table, opts: opts, ro: null, timer: null, lastW: 0 };
    f.size = function () {
      var m = opts.margin || { l: 54, r: 16, t: 12, b: 40 }, w = Math.floor(wrap.clientWidth) || opts.width || 560, h = opts.height || 240;
      w = Math.max(240, w);
      s.setAttribute("viewBox", "0 0 " + w + " " + h); s.setAttribute("width", w); s.setAttribute("height", h);
      f.lastW = w;
      f.g = { w: w, h: h, x0: m.l, x1: w - m.r, y0: h - m.b, y1: m.t };
      return f.g;
    };
    f.width = function () { return wrap.clientWidth ? Math.max(240, Math.floor(wrap.clientWidth)) : 0; };
    f.observe = function (redraw) { // redraw on width change: the first notice at once, later ones debounced 150 ms
      if (!root.ResizeObserver) return;
      var first = true;
      f.ro = new root.ResizeObserver(function () {
        var act = resizeAction(first, f.width(), f.lastW);
        first = false;
        clearTimeout(f.timer);
        if (act === "now") { redraw(); return; }
        f.timer = setTimeout(function () { if (resizeAction(false, f.width(), f.lastW) !== "none") redraw(); }, 150);
      });
      f.ro.observe(wrap);
    };
    f.destroy = function () {
      if (f.ro) f.ro.disconnect();
      clearTimeout(f.timer);
      if (wrap.parentNode) wrap.parentNode.removeChild(wrap);
    };
    f.setLabel = function (label) { s.setAttribute("aria-label", label); sum.textContent = label; };
    return f;
  }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
  function grid(parent, scale, g, ticks) {
    var gg = svg("g", {}, "ch-gridlines");
    ticks.forEach(function (v) { var y = r2(scale(v)); gg.appendChild(svg("line", { x1: g.x0, x2: g.x1, y1: y, y2: y }, "ch-grid")); });
    parent.appendChild(gg);
    return gg;
  }
  function axisBottom(parent, scale, g, o) {
    o = o || {};
    var ax = svg("g", {}, "ch-xaxis"), fmt = o.fmt || String;
    ax.appendChild(svg("line", { x1: g.x0, x2: g.x1, y1: g.y0, y2: g.y0 }, "ch-axis"));
    (o.ticks || []).forEach(function (v, i, all) {
      var x = r2(scale(v));
      if (x < g.x0 - 0.5 || x > g.x1 + 0.5) return;
      ax.appendChild(svg("line", { x1: x, x2: x, y1: g.y0, y2: g.y0 + 4 }, "ch-axis"));
      var anchor = x - g.x0 < 24 ? "start" : g.x1 - x < 24 ? "end" : "middle";
      ax.appendChild(svg("text", { x: x, y: g.y0 + 16, "text-anchor": anchor }, "ch-tick", fmt(v, i, all)));
    });
    if (o.title) ax.appendChild(svg("text", { x: (g.x0 + g.x1) / 2, y: g.h - 4, "text-anchor": "middle" }, "ch-label", o.title));
    parent.appendChild(ax);
    return ax;
  }
  function axisLeft(parent, scale, g, o) {
    o = o || {};
    var ax = svg("g", {}, "ch-yaxis"), fmt = o.fmt || String;
    (o.ticks || []).forEach(function (v) {
      var y = r2(scale(v));
      ax.appendChild(svg("text", { x: g.x0 - 6, y: y + 4, "text-anchor": "end" }, "ch-tick", fmt(v)));
    });
    if (o.title) ax.appendChild(svg("text", { x: 12, y: (g.y0 + g.y1) / 2, "text-anchor": "middle", transform: "rotate(-90 12 " + (g.y0 + g.y1) / 2 + ")" }, "ch-label", o.title));
    parent.appendChild(ax);
    return ax;
  }

  // ---------- multi-series line / area chart (S008; S009: zoom, brush, projections, bands, waits, markers) ----------
  // series: [{key, name, points: [[epochSecs, value, i?], …], slot?, dash?, projection?, expected?, exact?, markers?, projStyle?}]
  //   projStyle "dashed" | "dotted": the projection's stroke and legend key (S020: what-if now vs with change);
  //   slotKey: take the colour of the series with that key
  //   projection: {from: [t, v], to: [t, v], band: {early, late} | null} (CHARTS § 5.1); expected: [[t, v], …] (§ 4.6)
  //   opts.stacked (with area): series stack in order on the union of their times (chart 10)
  // opts: label, tz, fmtY, yTitle, xTitle, height, area, yLog, yMin, yMax, xDomain (range preset),
  //   waits [{from, to, kind, text}], now, steps (§ 5.1 `steps`; points' 3rd value indexes it), markers (bool),
  //   showExpected (default off), brush (bool: overview under the chart), minSpan (secs, default 300),
  //   onClick({series, t, value, step}), onZoom({from, to, zoomed, exact}) — exact: the caller should fetch exact points
  function line(container, series, opts) {
    opts = opts || {};
    hookTheme();
    var f = frame(container, opts), hidden = {}, data = [], xs = [], idx = -1, active = -1, sc = null, cross = null;
    var slotOf = slotter(), fmtY = opts.fmtY || fmtNum, tz = opts.tz || 0, minSpan = opts.minSpan || 300;
    var zoom = null, base = null, showExp = !!opts.showExpected, showWaits = true, drag = null, dragged = false, sel = null;
    var hoverWait = null, brush = null, bsc = null, bdrag = null, bsel = null, clickTimer = null;
    var handle = { svg: f.svg, table: f.table };
    if (opts.brush) {
      brush = svg("svg", { "aria-hidden": "true" }, "lc-brush");
      f.wrap.insertBefore(brush, f.svg.nextSibling);
    }

    function prepare(list) {
      data = (list || []).map(function (s) {
        var pts = (s.points || []).filter(function (p) { return num(p[0]); }).slice().sort(function (a, b) { return a[0] - b[0]; });
        return { key: s.key, name: s.name || String(s.key), points: pts, dash: s.dash, slot: s.slot || slotOf(s.slotKey || s.key), src: s,
          projection: s.projection || null, expected: s.expected || [], exact: s.exact, projStyle: s.projStyle || null };
      });
    }
    function visible() { return data.filter(function (s) { return !hidden[s.key]; }); }
    function stackUp(vis) { // opts.stacked: each visible series sits on the ones before it (tooltips keep raw values)
      var acc = xs.map(function () { return 0; });
      data.forEach(function (s) { s.lo = s.hi = null; });
      if (!opts.stacked) return;
      vis.forEach(function (s) {
        s.lo = xs.map(function (t, j) { return [t, acc[j]]; });
        s.hi = xs.map(function (t, j) { var v = valueAt(s.points, t); acc[j] += num(v) && v > 0 ? v : 0; return [t, acc[j]]; });
      });
    }
    function stackPath(s, x, y) {
      if (!s.hi.length) return "";
      return linePath(s.hi, x, y) + s.lo.slice().reverse().map(function (p) { return "L" + r2(x(p[0])) + "," + r2(y(p[1])); }).join("") + "Z";
    }
    function waits() { return showWaits ? opts.waits || [] : []; }

    function legendButton(text, pressed, keyCls, fn) {
      var b = el("button", "lc-leg" + (keyCls ? " " + keyCls : ""));
      b.type = "button";
      if (pressed !== null) b.setAttribute("aria-pressed", pressed ? "true" : "false");
      if (keyCls !== null) b.appendChild(el("span", "lc-key"));
      b.appendChild(doc.createTextNode(text));
      b.addEventListener("click", fn);
      f.legend.appendChild(b);
      return b;
    }
    function drawLegend() {
      clear(f.legend);
      if (data.length >= 2) data.forEach(function (s) {
        var b = legendButton(s.name, !hidden[s.key], slotClass(s.slot), function () { hidden[s.key] = !hidden[s.key]; draw(); });
        if (s.projStyle === "dotted") b.firstChild.classList.add("dotted"); else if (s.dash || s.projStyle) b.firstChild.classList.add("dashed");
      });
      if (data.some(function (s) { return s.expected.length; }))
        legendButton("Expected pace", showExp, "lc-k-exp", function () { showExp = !showExp; draw(); });
      if ((opts.waits || []).length) legendButton("Waits", showWaits, "lc-k-wait", function () { showWaits = !showWaits; draw(); });
      if (zoom) legendButton("Reset zoom", null, null, function () { setZoom(null); f.svg.focus(); }).classList.add("lc-reset");
    }
    function drawTable(vis) {
      clear(f.table);
      f.table.appendChild(el("caption", null, opts.label || "Chart data"));
      var tr = el("tr");
      tr.appendChild(el("th", null, "Time (" + tzLabel(tz) + ")"));
      vis.forEach(function (s) { tr.appendChild(el("th", null, s.name)); });
      f.table.appendChild(el("thead")).appendChild(tr);
      var body = f.table.appendChild(el("tbody")), rows = xs.length > 500 ? lttb(xs.map(function (x) { return [x, 0]; }), 500).map(function (p) { return p[0]; }) : xs;
      rows.forEach(function (t) {
        var r = el("tr");
        r.appendChild(el("th", null, formatTime(t, tz)));
        vis.forEach(function (s) { r.appendChild(el("td", null, fmtY(valueAt(s.points, t)))); });
        body.appendChild(r);
      });
    }
    function yScale(vis, g, lo0, hi0) {
      var vals = [];
      vis.forEach(function (s) {
        (s.hi || s.points).forEach(function (p) { if (num(p[1]) && (lo0 === undefined || (p[0] >= lo0 && p[0] <= hi0))) vals.push(p[1]); });
        if (s.projection) { if (s.projection.from) vals.push(s.projection.from[1]); if (s.projection.to) vals.push(s.projection.to[1]); }
        if (showExp) s.expected.forEach(function (p) { vals.push(p[1]); });
      });
      vals = vals.filter(num);
      var y;
      if (opts.yLog) {
        var pos = vals.filter(function (v) { return v > 0; });
        y = scaleLog().domain([pos.length ? Math.min.apply(null, pos) : 1, pos.length ? Math.max.apply(null, pos) : 10]).nice();
      } else {
        var lo = num(opts.yMin) ? opts.yMin : Math.min(0, Math.min.apply(null, vals.length ? vals : [0]));
        var hi = num(opts.yMax) ? opts.yMax : Math.max.apply(null, vals.length ? vals : [1]);
        if (hi <= lo) hi = lo + 1;
        y = scaleLinear().domain([lo, hi]);
        if (!num(opts.yMax)) y.nice(5);
      }
      return y.range([g.y0, g.y1]);
    }

    function draw() {
      var g = f.size(), vis = visible();
      clear(f.svg);
      xs = unionXs(vis);
      stackUp(vis);
      base = opts.xDomain ? opts.xDomain.slice() : fullDomain(vis, waits());
      if (base && base[1] <= base[0]) base = [base[0] - H, base[0] + H];
      if (zoom && base) { zoom = clampDomain(zoom, base, minSpan); if (!isZoomed(zoom, base)) zoom = null; }
      drawLegend();
      if (idx >= xs.length) idx = xs.length - 1;
      if (active >= vis.length) active = -1;
      f.wrap.classList.toggle("has-active", active >= 0);
      f.wrap.classList.toggle("is-zoomed", !!zoom);
      drawTable(vis);
      if (!xs.length) {
        f.svg.appendChild(svg("text", { x: (g.x0 + g.x1) / 2, y: (g.y0 + g.y1) / 2, "text-anchor": "middle" }, "ch-label", opts.empty || "No data yet."));
        sc = null; drawBrush(vis); return;
      }
      var xd = zoom || base;
      var x = scaleTime().domain(xd).range([g.x0, g.x1]).tz(tz);
      var y = yScale(vis, g);
      sc = { x: x, y: y, g: g };
      var nt = Math.max(3, Math.floor((g.x1 - g.x0) / 90)), span = xd[1] - xd[0], step = timeStep(span, nt);
      var yt = y.ticks(5), clipId = f.id + "-clip";
      var defs = f.svg.appendChild(svg("defs", {})), cp = defs.appendChild(svg("clipPath", { id: clipId }));
      cp.appendChild(svg("rect", { x: g.x0, y: g.y1 - 6, width: Math.max(0, g.x1 - g.x0), height: Math.max(0, g.y0 - g.y1 + 6) }));
      var wg = svg("g", { "clip-path": "url(#" + clipId + ")" }, "ch-waits");
      waits().forEach(function (w) {
        var a = Math.max(x(w.from), g.x0), b = Math.min(x(num(w.to) ? w.to : num(opts.now) ? opts.now : xd[1]), g.x1);
        if (b > a) wg.appendChild(svg("rect", { x: r2(a), y: g.y1, width: r2(Math.max(1, b - a)), height: Math.max(0, g.y0 - g.y1) }, "ch-wait"));
      });
      f.svg.appendChild(wg);
      grid(f.svg, y, g, yt);
      axisLeft(f.svg, y, g, { ticks: yt, fmt: fmtY, title: opts.yTitle });
      axisBottom(f.svg, x, g, { ticks: timeTicks(xd[0], xd[1], step, tz), fmt: function (t) { return formatTick(t, step, tz, span); },
        title: opts.xTitle || "time, " + tzLabel(tz) });
      var plot = svg("g", { "clip-path": "url(#" + clipId + ")" }, "ch-plot"), y0 = y(y.domain()[0]);
      vis.forEach(function (s, i) {
        var cls = slotClass(s.slot) + (i === active ? " is-active" : ""), b = bandPath(s.projection, x, y), pp = projPath(s.projection, x, y);
        if (b) plot.appendChild(svg("path", { d: b }, "ch-band " + cls));
        if (showExp && s.expected.length) plot.appendChild(svg("path", { d: linePath(s.expected, x, y) }, "ch-expected " + cls));
        if (opts.area) plot.appendChild(svg("path", { d: s.hi ? stackPath(s, x, y) : areaPath(s.points, x, y, y0) }, "ch-area " + cls + (s.hi ? " is-stacked" : "")));
        plot.appendChild(svg("path", { d: linePath(s.hi || s.points, x, y), "stroke-dasharray": s.dash || null }, "ch-line " + cls));
        if (pp) plot.appendChild(svg("path", { d: pp }, "ch-proj " + cls + (s.projStyle === "dotted" ? " is-dotted" : "")));
        if (opts.markers || s.src.markers) {
          var inView = s.points.filter(function (p) { return num(p[1]) && p[0] >= xd[0] && p[0] <= xd[1]; });
          if (inView.length <= 400) inView.forEach(function (p) {
            plot.appendChild(svg("circle", { cx: r2(x(p[0])), cy: r2(y(p[1])), r: 4 }, "ch-mark " + cls));
          });
        }
      });
      if (vis.length > 1 && vis.length <= 4) vis.forEach(function (s) { // direct labels at the line end
        var last = s.points[s.points.length - 1];
        if (last && num(last[1]) && last[0] >= xd[0] && last[0] <= xd[1])
          plot.appendChild(svg("text", { x: r2(Math.min(x(last[0]) + 4, g.x1)), y: r2(y(last[1]) - 6), "text-anchor": x(last[0]) > g.x1 - 60 ? "end" : "start" }, "ch-label", s.name));
      });
      f.svg.appendChild(plot);
      cross = svg("g", { visibility: "hidden" }, "ch-crosshair");
      cross.appendChild(svg("line", { x1: 0, x2: 0, y1: g.y1, y2: g.y0 }, "ch-cross"));
      vis.forEach(function (s) { cross.appendChild(svg("circle", { r: 4, cx: 0, cy: 0 }, "ch-dot " + slotClass(s.slot))); });
      f.svg.appendChild(cross);
      sel = svg("rect", { x: 0, y: g.y1, width: 0, height: Math.max(0, g.y0 - g.y1), visibility: "hidden" }, "ch-sel");
      f.svg.appendChild(sel);
      f.svg.appendChild(svg("rect", { x: g.x0, y: g.y1, width: Math.max(0, g.x1 - g.x0), height: Math.max(0, g.y0 - g.y1) }, "ch-overlay"));
      if (idx >= 0 && xs[idx] >= xd[0] && xs[idx] <= xd[1]) setCross(idx, null); else if (idx >= 0) hideCross();
      drawBrush(vis);
    }

    function drawBrush(vis) { // overview of the whole base range with the zoom window marked
      if (!brush) return;
      clear(brush);
      var w = f.g ? f.g.w : 560, h = 44, g = { x0: f.g ? f.g.x0 : 54, x1: f.g ? f.g.x1 : w - 16, y0: h - 4, y1: 4, w: w, h: h };
      brush.setAttribute("viewBox", "0 0 " + w + " " + h); brush.setAttribute("width", w); brush.setAttribute("height", h);
      if (!base || !xs.length) { bsc = null; return; }
      var x = scaleTime().domain(base).range([g.x0, g.x1]).tz(tz), y = yScale(vis, g);
      bsc = { x: x, g: g };
      brush.appendChild(svg("rect", { x: g.x0, y: g.y1, width: g.x1 - g.x0, height: g.y0 - g.y1 }, "ch-brush-bg"));
      vis.forEach(function (s) { brush.appendChild(svg("path", { d: linePath(s.points, x, y) }, "ch-line ch-thin " + slotClass(s.slot))); });
      var z = zoom || base;
      bsel = svg("rect", { x: r2(x(z[0])), y: g.y1, width: r2(Math.max(2, x(z[1]) - x(z[0]))), height: g.y0 - g.y1 }, "ch-brush-sel" + (zoom ? "" : " is-full"));
      brush.appendChild(bsel);
    }

    function setZoom(d) {
      zoom = d && base ? clampDomain(d, base, minSpan) : null;
      if (zoom && !isZoomed(zoom, base)) zoom = null;
      hoverWait = null;
      draw();
      if (opts.onZoom) {
        var z = zoom || base || [0, 0];
        opts.onZoom({ from: Math.floor(z[0]), to: Math.ceil(z[1]), zoomed: !!zoom, exact: needsExact(visible(), zoom, base) });
      }
    }

    function setCross(i, pos) {
      if (!sc || i < 0 || i >= xs.length) return hideCross();
      idx = i;
      var t = xs[i], vis = visible(), cx = r2(sc.x(t)), lines = [formatTime(t, tz)], said = [];
      cross.setAttribute("visibility", "visible");
      var ln = cross.firstChild; ln.setAttribute("x1", cx); ln.setAttribute("x2", cx);
      vis.forEach(function (s, k) {
        var v = valueAt(s.points, t), dot = cross.childNodes[k + 1];
        if (!s.points.length) { dot.setAttribute("visibility", "hidden"); return; } // projection-only (S020 what-if)
        if (v === null || !num(v)) { dot.setAttribute("visibility", "hidden"); } else {
          dot.setAttribute("visibility", "visible"); dot.setAttribute("cx", cx); dot.setAttribute("cy", r2(sc.y(s.hi ? valueAt(s.hi, t) : v)));
        }
        lines.push((k === active ? "▸ " : "") + s.name + ": " + fmtY(v));
        said.push(s.name + " " + fmtY(v));
        var st = stepAt(s, t);
        if (st) stepLines(st).forEach(function (l) { lines.push("  " + l); said.push(l); });
      });
      var w = hoverWait || waitAt(waits(), t, opts.now);
      if (w) { lines.push(waitLine(w)); said.push(waitLine(w)); }
      f.live.textContent = formatTime(t, tz) + ": " + said.join(", ");
      var r = f.svg.getBoundingClientRect(), k2 = r.width / sc.g.w;
      if (!pos) pos = { x: r.left + cx * k2, y: r.top + (sc.g.y1 + 8) * k2 };
      var tip = tooltip(lines, pos.x, pos.y);
      f.svg.setAttribute("aria-describedby", f.id + "-sum " + tip.id);
    }
    function stepAt(s, t) { // the step whose point sits exactly at t (step level: point[2] indexes opts.steps)
      if (!opts.steps) return null;
      var i = nearestIndex(s.points.map(function (p) { return p[0]; }), t), p = s.points[i];
      return p && p[0] === t && num(p[2]) ? opts.steps[p[2]] || null : null;
    }
    function hideCross() {
      if (cross) cross.setAttribute("visibility", "hidden");
      tooltip(null);
      f.svg.setAttribute("aria-describedby", f.id + "-sum");
    }
    function toPlot(ev) {
      var r = f.svg.getBoundingClientRect(), k = sc.g.w / (r.width || 1);
      return { x: (ev.clientX - r.left) * k, y: (ev.clientY - r.top) * k };
    }
    function onMove(ev) {
      if (!sc) return;
      var p = toPlot(ev);
      if (drag) {
        var a = Math.max(sc.g.x0, Math.min(drag.x, p.x)), b = Math.min(sc.g.x1, Math.max(drag.x, p.x));
        if (Math.abs(p.x - drag.x) >= 4) { dragged = true; sel.setAttribute("visibility", "visible"); sel.setAttribute("x", r2(a)); sel.setAttribute("width", r2(b - a)); hideCross(); }
        return;
      }
      if (p.x < sc.g.x0 || p.x > sc.g.x1 || p.y < sc.g.y1 || p.y > sc.g.y0) return hideCross();
      var t = sc.x.invert(p.x);
      hoverWait = waitAt(waits(), t, opts.now);
      setCross(nearestIndex(xs, t), { x: ev.clientX, y: ev.clientY });
    }
    function onDown(ev) {
      if (!sc || ev.button !== 0) return;
      var p = toPlot(ev);
      if (p.x < sc.g.x0 || p.x > sc.g.x1 || p.y < sc.g.y1 || p.y > sc.g.y0) return;
      drag = { x: p.x }; dragged = false;
      if (f.svg.setPointerCapture) try { f.svg.setPointerCapture(ev.pointerId); } catch (e) { /* synthetic events */ }
    }
    function onUp(ev) {
      if (!drag || !sc) { drag = null; return; }
      var d = zoomFromDrag(sc.x.domain(), [sc.g.x0, sc.g.x1], drag.x, toPlot(ev).x, minSpan);
      drag = null;
      if (sel) sel.setAttribute("visibility", "hidden");
      if (d && dragged) setZoom(d);
    }
    function onDbl(ev) { ev.preventDefault(); clearTimeout(clickTimer); if (zoom) setZoom(null); }
    function onLeave() { if (doc.activeElement !== f.svg) hideCross(); }
    function onKey(ev) {
      if (!xs.length) return;
      var k = ev.key, n = visible().length, used = true;
      if (k === "ArrowRight") setCross(idx < 0 ? 0 : Math.min(xs.length - 1, idx + 1));
      else if (k === "ArrowLeft") setCross(idx < 0 ? xs.length - 1 : Math.max(0, idx - 1));
      else if (k === "Home") setCross(0);
      else if (k === "End") setCross(xs.length - 1);
      else if ((k === "ArrowUp" || k === "ArrowDown") && n) { active = (active + (k === "ArrowDown" ? 1 : n - 1) + (active < 0 && k === "ArrowUp" ? 1 : 0)) % n; draw(); setCross(idx < 0 ? xs.length - 1 : idx); }
      else if (k === "Enter" && opts.onClick && idx >= 0) {
        var s = visible()[active >= 0 ? active : 0];
        if (s) opts.onClick({ series: s.src, t: xs[idx], value: valueAt(s.points, xs[idx]), step: stepAt(s, xs[idx]) });
      } else if (k === "Escape") {
        if (zoom) setZoom(null);
        else { idx = -1; if (active >= 0) { active = -1; draw(); } hideCross(); }
      } else used = false;
      if (used) ev.preventDefault();
    }
    function onClick(ev) {
      if (dragged) { dragged = false; return; } // the end of a zoom drag is not a click
      if (!opts.onClick || !sc || idx < 0) return;
      var t = xs[idx], best = null, bd = 1e9, py = toPlot(ev).y;
      visible().forEach(function (s) { var v = valueAt(s.points, t); if (num(v) && Math.abs(sc.y(v) - py) < bd) { bd = Math.abs(sc.y(v) - py); best = s; } });
      if (!best) return;
      var d = { series: best.src, t: t, value: valueAt(best.points, t), step: stepAt(best, t) };
      clearTimeout(clickTimer); // wait out a double-click (reset zoom), so it never drills down twice
      clickTimer = setTimeout(function () { opts.onClick(d); }, ev.detail > 1 ? 1e9 : 250);
      if (ev.detail > 1) clearTimeout(clickTimer);
    }
    function brushX(ev) { var r = brush.getBoundingClientRect(); return (ev.clientX - r.left) * (bsc.g.w / (r.width || 1)); }
    function onBDown(ev) {
      if (!bsc || ev.button !== 0) return;
      bdrag = { x: brushX(ev) };
      if (brush.setPointerCapture) try { brush.setPointerCapture(ev.pointerId); } catch (e) { /* synthetic events */ }
    }
    function onBMove(ev) {
      if (!bdrag || !bsc) return;
      var p = brushX(ev), a = Math.max(bsc.g.x0, Math.min(bdrag.x, p)), b = Math.min(bsc.g.x1, Math.max(bdrag.x, p));
      if (b - a >= 4) { bsel.setAttribute("x", r2(a)); bsel.setAttribute("width", r2(b - a)); bsel.classList.remove("is-full"); }
    }
    function onBUp(ev) {
      if (!bdrag || !bsc) { bdrag = null; return; }
      var d = zoomFromDrag(base, [bsc.g.x0, bsc.g.x1], bdrag.x, brushX(ev), minSpan);
      bdrag = null;
      if (d) setZoom(d); else drawBrush(visible());
    }
    var listeners = [[f.svg, "pointermove", onMove], [f.svg, "pointerleave", onLeave], [f.svg, "pointerdown", onDown],
      [f.svg, "pointerup", onUp], [f.svg, "dblclick", onDbl], [f.svg, "keydown", onKey], [f.svg, "blur", hideCross], [f.svg, "click", onClick]];
    if (brush) listeners.push([brush, "pointerdown", onBDown], [brush, "pointermove", onBMove], [brush, "pointerup", onBUp], [brush, "dblclick", onDbl]);
    listeners.forEach(function (l) { l[0].addEventListener(l[1], l[2]); });

    handle.redraw = draw;
    handle.update = function (list, o) { // live update keeps the zoom (CHARTS § 4.8); o may carry new waits, steps, now
      if (o) ["waits", "steps", "now", "xDomain"].forEach(function (k) { if (k in o) opts[k] = o[k]; });
      prepare(list); draw(); return handle;
    };
    handle.resize = draw;
    handle.zoom = function (d) { setZoom(d); return handle; };
    handle.resetZoom = function () { setZoom(null); return handle; };
    handle.domain = function () { return (zoom || base || []).slice(); };
    handle.setLabel = function (label) { opts.label = label; f.setLabel(label); };
    handle.destroy = function () {
      listeners.forEach(function (l) { l[0].removeEventListener(l[1], l[2]); });
      clearTimeout(clickTimer);
      var i = liveCharts.indexOf(handle);
      if (i >= 0) liveCharts.splice(i, 1);
      tooltip(null);
      f.destroy();
    };
    prepare(series);
    f.observe(draw);
    liveCharts.push(handle);
    draw();
    return handle;
  }
  function area(container, series, opts) { opts = opts || {}; opts.area = true; return line(container, series, opts); }

  // ---------- S010: focusable marks shared by bar, donut and bullet (§ 6.4: ← → mark, ↑ ↓ series, Enter, Escape) ----------
  // A mark is {node, lines (tooltip text), datum (onClick argument)}; nodes carry data-i.
  function markNav(f, opts, stride) {
    var nav = { marks: [], idx: -1, stride: stride || 1 };
    function at(ev) {
      for (var t = ev.target; t && t !== f.svg; t = t.parentNode) if (t.getAttribute && t.getAttribute("data-i") !== null) return +t.getAttribute("data-i");
      return -1;
    }
    nav.show = function (i, pos) {
      nav.idx = i;
      nav.marks.forEach(function (m, k) { m.node.classList.toggle("is-focus", k === i); });
      var m = nav.marks[i];
      if (!m) { tooltip(null); return; }
      if (!pos) { var r = m.node.getBoundingClientRect(); pos = { x: r.left + r.width / 2, y: r.top + r.height / 2 }; }
      tooltip(m.lines, pos.x, pos.y);
      f.live.textContent = m.lines.join(". ");
    };
    nav.set = function (marks) { // after a redraw: keep the focused index when it still exists, without a tooltip
      nav.marks = marks;
      if (nav.idx >= marks.length) nav.idx = marks.length - 1;
      if (nav.idx >= 0 && marks[nav.idx]) marks[nav.idx].node.classList.add("is-focus");
    };
    function onMove(ev) {
      var i = at(ev);
      if (i >= 0) nav.show(i, { x: ev.clientX, y: ev.clientY });
      else if (doc.activeElement !== f.svg) nav.show(-1);
      else tooltip(null);
    }
    function onLeave() { if (doc.activeElement !== f.svg) nav.show(-1); else tooltip(null); }
    function onClick(ev) { var i = at(ev); if (i >= 0 && opts.onClick && nav.marks[i]) opts.onClick(nav.marks[i].datum); }
    function onKey(ev) {
      var n = nav.marks.length, i = nav.idx, k = ev.key, st = nav.stride, used = true;
      if (!n) return;
      if (k === "ArrowRight") i = i < 0 ? 0 : Math.min(n - 1, i + st);
      else if (k === "ArrowLeft") i = i < 0 ? n - 1 : Math.max(0, i - st);
      else if (k === "ArrowDown") i = i < 0 ? 0 : Math.min(n - 1, i + 1);
      else if (k === "ArrowUp") i = i < 0 ? 0 : Math.max(0, i - 1);
      else if (k === "Home") i = 0;
      else if (k === "End") i = n - 1;
      else if (k === "Enter") { if (i >= 0 && opts.onClick) opts.onClick(nav.marks[i].datum); }
      else if (k === "Escape") i = -1;
      else used = false;
      if (!used) return;
      ev.preventDefault();
      if (k !== "Enter") nav.show(i);
    }
    function onBlur() { nav.show(-1); }
    nav.listeners = [[f.svg, "pointermove", onMove], [f.svg, "pointerleave", onLeave], [f.svg, "click", onClick],
      [f.svg, "keydown", onKey], [f.svg, "blur", onBlur]];
    nav.listeners.forEach(function (l) { l[0].addEventListener(l[1], l[2]); });
    return nav;
  }
  // Common chart shell: frame, legend toggles, table, live list, destroy.
  function shell(container, opts, draw) {
    hookTheme();
    var f = frame(container, opts), h = { svg: f.svg, table: f.table, frame: f, hidden: {} };
    h.legendButton = function (text, pressed, keyCls, fn) {
      var b = el("button", "lc-leg" + (keyCls ? " " + keyCls : ""));
      b.type = "button";
      if (pressed !== null) b.setAttribute("aria-pressed", pressed ? "true" : "false");
      b.appendChild(el("span", "lc-key lc-key-box"));
      b.appendChild(doc.createTextNode(text));
      b.addEventListener("click", fn);
      f.legend.appendChild(b);
      return b;
    };
    h.toggles = function (items) { // [{key, name, slot}] → legend toggles bound to h.hidden
      clear(f.legend);
      if (items.length < 2) return;
      items.forEach(function (s) {
        h.legendButton(s.name, !h.hidden[s.key], slotClass(s.slot), function () { h.hidden[s.key] = !h.hidden[s.key]; draw(); });
      });
    };
    h.drawTable = function (head, rows) {
      clear(f.table);
      f.table.appendChild(el("caption", null, opts.label || "Chart data"));
      var tr = el("tr");
      head.forEach(function (c) { tr.appendChild(el("th", null, c)); });
      f.table.appendChild(el("thead")).appendChild(tr);
      var body = f.table.appendChild(el("tbody"));
      rows.forEach(function (r) {
        var row = el("tr");
        r.forEach(function (c, i) { row.appendChild(el(i ? "td" : "th", null, c)); });
        body.appendChild(row);
      });
    };
    h.empty = function (g) {
      f.svg.appendChild(svg("text", { x: (g.x0 + g.x1) / 2, y: (g.y0 + g.y1) / 2, "text-anchor": "middle" }, "ch-label", opts.empty || "No data yet."));
    };
    h.nav = markNav(f, opts, 1);
    h.redraw = draw; h.resize = draw;
    h.setLabel = function (label) { opts.label = label; f.setLabel(label); };
    h.destroy = function () {
      h.nav.listeners.forEach(function (l) { l[0].removeEventListener(l[1], l[2]); });
      var i = liveCharts.indexOf(h);
      if (i >= 0) liveCharts.splice(i, 1);
      tooltip(null);
      f.destroy();
    };
    f.observe(function () { h.redraw(); });
    liveCharts.push(h);
    return h;
  }
  function inkClass(slot, cls) { // label ink inside a bar: from the computed series colour (§ 6.3)
    var c = colors(), col = cls === "ok" ? c.ok : cls === "warn" ? c.warn : cls === "bad" ? c.bad : slot === "other" || !slot ? c["chart-other"] : c["chart-" + slot];
    return "ink-" + inkFor(col);
  }

  // ---------- bar chart (S010): vertical or horizontal; grouped, stacked or 100 % normalised ----------
  // rows: [{key, label, values: [v per series], cls?: [class per series] | class, marks?: [expected v per series]}]
  //   marks (not with stacked): a tick across each bar at the expected value, named opts.markName ("expected")
  // opts: series [{key, name, slot}] (default one "Value"), horizontal, stacked, normalize, fmt (value text),
  //   fmtTick, cap (values above draw at cap, labelled "≥"), refs [{value, label}], labels (default true),
  //   yMax, xTitle, yTitle, height, margin, label, empty, onClick({row, series, value}),
  //   catTick(row, i) → the axis text of a row (default its label; tooltips and the table keep the label)
  function bar(container, rows, opts) {
    opts = opts || {};
    var series = opts.series || [{ key: "value", name: opts.valueName || "Value" }], slotOf = slotter(), data = [];
    var fmt = opts.fmt || (opts.normalize ? fmtPct : fmtNum), horiz = !!opts.horizontal, h, userM = opts.margin, userH = opts.height;
    function prepare(list, ser) {
      data = list || [];
      if (ser) series = ser;
      series = series.map(function (s) { return { key: s.key, name: s.name || String(s.key), slot: s.slot || slotOf(s.key) }; });
    }
    function cls(row, j) { var c = row.cls; return Array.isArray(c) ? c[j] || "" : c || ""; }
    function draw() {
      var labW = horiz ? Math.min(160, 12 + 6.6 * data.reduce(function (m, r) { return Math.max(m, String(r.label).length); }, 4)) : 54;
      if (!userM) opts.margin = horiz ? { l: labW, r: 16, t: 8, b: 32 } : { l: 54, r: 16, t: 12, b: 40 };
      if (!userH && horiz) opts.height = Math.max(80, 40 + data.length * 30);
      var g = h.frame.size(), vis = [], marks = [];
      series.forEach(function (s, j) { if (!h.hidden[s.key]) vis.push({ s: s, j: j }); });
      clear(h.frame.svg);
      h.toggles(series);
      var hasMk = !opts.stacked && data.some(function (r) { return (r.marks || []).some(num); }), mkName = opts.markName || "expected";
      h.drawTable(["Row"].concat(series.map(function (s) { return s.name; })).concat(hasMk ? series.map(function (s) { return s.name + " " + mkName; }) : []), data.map(function (r) {
        return [String(r.label)].concat(series.map(function (s, j) { return fmt((r.values || [])[j]); }))
          .concat(hasMk ? series.map(function (s, j) { return num((r.marks || [])[j]) ? fmt(r.marks[j]) : "–"; }) : []);
      }));
      h.nav.stride = opts.stacked ? 1 : Math.max(1, vis.length);
      if (!data.length || !vis.length) { h.empty(g); h.nav.set([]); return; }
      var val = function (r, j) { var v = (r.values || [])[j]; return num(v) ? (num(opts.cap) ? Math.min(v, opts.cap) : v) : null; };
      var stacks = opts.stacked ? stackOffsets(data.map(function (r) { return vis.map(function (o) { return val(r, o.j); }); }), opts.normalize) : null;
      var lo = 0, hi = 0;
      data.forEach(function (r, i) {
        if (stacks) { var st = stacks[i]; if (st.length) hi = Math.max(hi, st[st.length - 1][1]); }
        else vis.forEach(function (o) {
          var v = val(r, o.j), m = hasMk ? (r.marks || [])[o.j] : null;
          if (v !== null) { hi = Math.max(hi, v); lo = Math.min(lo, v); }
          if (num(m)) hi = Math.max(hi, num(opts.cap) ? Math.min(m, opts.cap) : m);
        });
      });
      (opts.refs || []).forEach(function (rf) { if (num(rf.value)) hi = Math.max(hi, rf.value); });
      if (num(opts.yMax)) hi = Math.max(hi, opts.yMax);
      if (opts.normalize) hi = 1;
      if (!(hi > lo)) hi = lo + 1;
      var vs = scaleLinear().domain([lo, hi]).range(horiz ? [g.x0, g.x1] : [g.y0, g.y1]);
      if (!opts.normalize) vs.nice(5);
      var band = scaleBand().domain(data.map(function (r, i) { return i; })).range(horiz ? [g.y1, g.y0] : [g.x0, g.x1]).padding(0.2);
      var bw = band.bandwidth(), groups = opts.stacked ? 1 : vis.length, sub = bw / groups, th = Math.min(24, Math.max(2, sub - (groups > 1 ? 2 : 0)));
      var ticks = vs.ticks(horiz ? Math.max(2, Math.floor((g.x1 - g.x0) / 80)) : 5), tf = opts.fmtTick || (opts.normalize ? function (v) { return Math.round(100 * v) + " %"; } : fmt);
      var gg = svg("g", {}, "ch-gridlines");
      ticks.forEach(function (v) {
        var p = r2(vs(v));
        gg.appendChild(horiz ? svg("line", { x1: p, x2: p, y1: g.y1, y2: g.y0 }, "ch-grid") : svg("line", { x1: g.x0, x2: g.x1, y1: p, y2: p }, "ch-grid"));
      });
      h.frame.svg.appendChild(gg);
      var catFmt = function (i) { return opts.catTick ? String(opts.catTick(data[i], i)) : String(data[i].label); };
      if (horiz) {
        axisBottom(h.frame.svg, vs, g, { ticks: ticks, fmt: tf, title: opts.xTitle });
        data.forEach(function (r, i) {
          h.frame.svg.appendChild(svg("text", { x: g.x0 - 6, y: r2(band(i) + bw / 2 + 4), "text-anchor": "end" }, "ch-tick", catFmt(i)));
        });
      } else {
        axisLeft(h.frame.svg, vs, g, { ticks: ticks, fmt: tf, title: opts.yTitle });
        var every = Math.max(1, Math.ceil(data.length * 44 / Math.max(1, g.x1 - g.x0)));
        axisBottom(h.frame.svg, function (i) { return band(i) + bw / 2; }, g, { ticks: data.map(function (r, i) { return i; }).filter(function (i) { return i % every === 0; }), fmt: catFmt, title: opts.xTitle });
      }
      var layer = h.frame.svg.appendChild(svg("g", {}, "ch-bars")), labels = opts.labels !== false, base = vs(Math.max(0, lo));
      data.forEach(function (r, i) {
        vis.forEach(function (o, k) {
          var raw = (r.values || [])[o.j], v = val(r, o.j);
          if (v === null) return;
          var a, b, last = true;
          if (stacks) { a = vs(stacks[i][k][0]); b = vs(stacks[i][k][1]); last = !vis.slice(k + 1).some(function (o2) { var w = val(r, o2.j); return w > 0; }); if (stacks[i][k][1] === stacks[i][k][0]) return; }
          else { a = base; b = vs(v); }
          var c0 = band(i) + (stacks ? 0 : k * sub) + ((stacks ? bw : sub) - th) / 2, len = Math.abs(b - a), pos = v >= 0;
          var x, y, w, hh, end = last && pos ? (horiz ? "right" : "top") : null;
          if (horiz) { x = Math.min(a, b); y = c0; w = len; hh = th; } else { x = c0; y = Math.min(a, b); w = th; hh = len; }
          var extra = cls(r, o.j), node = svg("path", { d: barPath(x, y, w, hh, 4, end), "data-i": marks.length }, "ch-barm " + slotClass(o.s.slot) + (extra ? " " + extra : ""));
          layer.appendChild(node);
          var capped = num(opts.cap) && num(raw) && raw > opts.cap;
          var shown = stacks && opts.normalize ? fmtPct(stacks[i][k][1] - stacks[i][k][0]) : (capped ? "≥ " : "") + fmt(raw);
          var lines = [String(r.label)];
          if (stacks && opts.normalize) lines.push(o.s.name + ": " + shown + " (" + fmt(raw) + ")");
          else if (vis.length > 1 || opts.series) lines.push(o.s.name + ": " + fmt(raw));
          else lines.push(fmt(raw));
          var mk = hasMk ? (r.marks || [])[o.j] : null;
          if (num(mk)) { // expected tick across the bar (row.marks, one value per series; § 3 chart 20)
            var mp = r2(vs(num(opts.cap) ? Math.min(mk, opts.cap) : mk));
            layer.appendChild(horiz ? svg("line", { x1: mp, x2: mp, y1: r2(c0 - 3), y2: r2(c0 + th + 3) }, "ch-expm") : svg("line", { x1: r2(c0 - 3), x2: r2(c0 + th + 3), y1: mp, y2: mp }, "ch-expm"));
            lines.push(mkName + ": " + fmt(mk) + (num(raw) && raw > mk ? " · over" : ""));
          }
          marks.push({ node: node, lines: lines, datum: { row: r, series: o.s, value: raw } });
          if (!labels) return;
          var t = shown, mid;
          if (stacks) { // inside the segment when it fits
            if (labelFits(t, len) && th >= 14) {
              mid = horiz ? [x + w / 2, y + hh / 2 + 4] : [x + w / 2, y + hh / 2 + 4];
              layer.appendChild(svg("text", { x: r2(mid[0]), y: r2(mid[1]), "text-anchor": "middle" }, "ch-vin " + inkClass(o.s.slot, extra), t));
            }
          } else if (horiz) {
            if (labelFits(t, g.x1 - (x + w))) layer.appendChild(svg("text", { x: r2(x + w + 4), y: r2(y + hh / 2 + 4) }, "ch-vlabel", t));
            else if (labelFits(t, w) && th >= 14) layer.appendChild(svg("text", { x: r2(x + w - 4), y: r2(y + hh / 2 + 4), "text-anchor": "end" }, "ch-vin " + inkClass(o.s.slot, extra), t));
          } else if (labelFits(t, sub + 2) && y - g.y1 >= 12) {
            layer.appendChild(svg("text", { x: r2(x + w / 2), y: r2(y - 4), "text-anchor": "middle" }, "ch-vlabel", t));
          } else if (labelFits(t, w) && hh >= 18) { // no room above (top of the scale): inside the bar's end
            layer.appendChild(svg("text", { x: r2(x + w / 2), y: r2(y + 13), "text-anchor": "middle" }, "ch-vin " + inkClass(o.s.slot, extra), t));
          }
        });
      });
      (opts.refs || []).forEach(function (rf) { // reference lines (1.0 pace, expected)
        if (!num(rf.value)) return;
        var p = r2(vs(rf.value));
        h.frame.svg.appendChild(horiz ? svg("line", { x1: p, x2: p, y1: g.y1, y2: g.y0 }, "ch-refl") : svg("line", { x1: g.x0, x2: g.x1, y1: p, y2: p }, "ch-refl"));
        if (rf.label) h.frame.svg.appendChild(horiz ? svg("text", { x: p + 3, y: g.y1 + 9 }, "ch-tick", rf.label) : svg("text", { x: g.x1, y: p - 4, "text-anchor": "end" }, "ch-tick", rf.label));
      });
      h.nav.set(marks);
    }
    h = shell(container, opts, draw);
    h.update = function (list, ser) { prepare(list, ser); draw(); return h; };
    prepare(rows);
    draw();
    return h;
  }

  // ---------- donut (S010): centre total, legend toggles, small slices folded into "other" ----------
  // slices: [{key, name, value, slot?}]; opts: fmt (value text), centerLabel ("total"), minFrac (0.03), maxSlices (8),
  //   height, label, empty, onClick({slice})
  function donut(container, slices, opts) {
    opts = opts || {};
    var all = [], slotOf = slotter(), fmt = opts.fmt || fmtNum, h;
    if (!opts.height) opts.height = 220;
    function prepare(list) {
      all = (list || []).map(function (s) { return { key: s.key, name: s.name || String(s.key), value: s.value, slot: s.slot || slotOf(s.key), src: s }; });
    }
    function draw() {
      opts.margin = { l: 8, r: 8, t: 8, b: 8 };
      var g = h.frame.size(), marks = [];
      clear(h.frame.svg);
      var shown = all.filter(function (s) { return !h.hidden[s.key]; });
      var fold = foldSlices(shown, opts.minFrac, opts.maxSlices || 8), sl = fold.slices;
      h.toggles(all);
      var share = function (v) { return fold.total ? fmtPct(v / fold.total) : "–"; };
      var rows = [];
      sl.forEach(function (s) {
        if (s.folded) s.folded.forEach(function (x) { rows.push([x.name + " (in Other)", fmt(x.value), share(x.value)]); });
        else rows.push([s.name, fmt(s.value), share(s.value)]);
      });
      rows.push(["Total", fmt(fold.total), fold.total ? "100 %" : "–"]);
      h.drawTable(["Slice", "Value", "Share"], rows);
      if (!sl.length) { h.empty(g); h.nav.set([]); return; }
      var cx = (g.x0 + g.x1) / 2, cy = (g.y0 + g.y1) / 2, r1 = Math.max(20, Math.min(g.x1 - g.x0, g.y0 - g.y1) / 2), r0 = r1 * 0.72;
      var angs = pieAngles(sl.map(function (s) { return s.value; })), layer = h.frame.svg.appendChild(svg("g", {}, "ch-donut"));
      sl.forEach(function (s, i) {
        var node = svg("path", { d: arcPath(cx, cy, r0, r1, angs[i][0], angs[i][1]), "data-i": i }, "ch-slice " + slotClass(s.slot));
        layer.appendChild(node);
        var lines = [s.name, fmt(s.value) + " · " + share(s.value)];
        if (s.folded) s.folded.slice(0, 6).forEach(function (x) { lines.push("  " + x.name + ": " + fmt(x.value)); });
        if (s.folded && s.folded.length > 6) lines.push("  … " + (s.folded.length - 6) + " more");
        marks.push({ node: node, lines: lines, datum: { slice: s.src || s } });
      });
      h.frame.svg.appendChild(svg("text", { x: r2(cx), y: r2(cy + 2), "text-anchor": "middle" }, "ch-center", fmt(fold.total)));
      h.frame.svg.appendChild(svg("text", { x: r2(cx), y: r2(cy + 18), "text-anchor": "middle" }, "ch-tick", opts.centerLabel || "total"));
      h.nav.set(marks);
    }
    h = shell(container, opts, draw);
    h.update = function (list) { prepare(list); draw(); return h; };
    prepare(slices);
    draw();
    return h;
  }

  // ---------- bullet / gauge (S010): value bar on a track, expected tick, qualitative ranges ----------
  // items: {label, value, expected, ranges: [ascending thresholds], max, fmt} or an array of them;
  // opts: gauge (semicircle), fmt, height, label, empty, onClick({item})
  function bullet(container, items, opts) {
    opts = opts || {};
    var list = [], h, userH = opts.height;
    function prepare(x) { list = Array.isArray(x) ? x : x ? [x] : []; }
    function draw() {
      var n = list.length, gauge = !!opts.gauge;
      if (!userH) opts.height = gauge ? 150 : Math.max(60, 16 + n * 44);
      opts.margin = gauge ? { l: 8, r: 8, t: 8, b: 8 } : { l: Math.min(160, 12 + 6.6 * list.reduce(function (m, it) { return Math.max(m, String(it.label || "").length); }, 4)), r: 16, t: 8, b: 8 };
      var g = h.frame.size(), marks = [];
      clear(h.frame.svg); clear(h.frame.legend);
      h.drawTable(["Measure", "Value", "Expected", "Status"], list.map(function (it) {
        var f2 = it.fmt || opts.fmt || fmtNum, b = bulletScale(it);
        return [String(it.label || ""), f2(it.value), num(it.expected) ? f2(it.expected) : "–", b.over ? "over" : num(it.expected) ? "within" : "–"];
      }));
      if (!n) { h.empty(g); h.nav.set([]); return; }
      list.forEach(function (it, i) {
        var f2 = it.fmt || opts.fmt || fmtNum, b = bulletScale(it), grp = svg("g", { "data-i": i }, "ch-bullet" + (b.over ? " is-over" : ""));
        var word = b.over ? " · over" : "", lines = [String(it.label || ""), f2(it.value) + (num(it.expected) ? " of " + f2(it.expected) + " expected" : "") + word];
        if (it.note) lines.push(String(it.note));
        if (gauge) {
          var w = (g.x1 - g.x0) / n, cx = g.x0 + w * (i + 0.5), r1 = Math.max(20, Math.min(w / 2 - 6, g.y0 - g.y1 - 30)), r0 = r1 * 0.72, cy = g.y1 + r1 + 4;
          grp.appendChild(svg("path", { d: arcPath(cx, cy, r0, r1, -Math.PI / 2, Math.PI / 2) }, "ch-track"));
          b.bands.forEach(function (bd, k) {
            grp.appendChild(svg("path", { d: arcPath(cx, cy, r1 + 2, r1 + 5, gaugeAngle(bd[0] / b.max), gaugeAngle(bd[1] / b.max)) }, "ch-range r" + Math.min(k + 1, 3)));
          });
          var fv = num(it.value) ? it.value / b.max : 0;
          if (fv > 0) grp.appendChild(svg("path", { d: arcPath(cx, cy, r0, r1, -Math.PI / 2, gaugeAngle(fv)) }, "ch-val"));
          if (num(it.expected)) {
            var ea = gaugeAngle(it.expected / b.max), sn = Math.sin(ea), cs = Math.cos(ea);
            grp.appendChild(svg("line", { x1: r2(cx + (r0 - 3) * sn), y1: r2(cy - (r0 - 3) * cs), x2: r2(cx + (r1 + 3) * sn), y2: r2(cy - (r1 + 3) * cs) }, "ch-exp"));
          }
          grp.appendChild(svg("text", { x: r2(cx), y: r2(cy - 4), "text-anchor": "middle" }, "ch-center", f2(it.value) + word));
          grp.appendChild(svg("text", { x: r2(cx), y: r2(cy + 14), "text-anchor": "middle" }, "ch-tick", String(it.label || "")));
          if (it.note) grp.appendChild(svg("text", { x: r2(cx), y: r2(cy + 28), "text-anchor": "middle" }, "ch-tick", String(it.note)));
        } else {
          var rowH = (g.y0 - g.y1) / n, yc = g.y1 + rowH * (i + 0.5), xs2 = scaleLinear().domain([0, b.max]).range([g.x0, g.x1 - 60]);
          grp.appendChild(svg("text", { x: g.x0 - 6, y: r2(yc + 4), "text-anchor": "end" }, "ch-tick", String(it.label || "")));
          grp.appendChild(svg("rect", { x: g.x0, y: r2(yc - 9), width: r2(xs2(b.max) - g.x0), height: 18, rx: 3 }, "ch-track"));
          b.bands.forEach(function (bd, k) {
            grp.appendChild(svg("rect", { x: r2(xs2(bd[0])), y: r2(yc - 9), width: r2(Math.max(0, xs2(bd[1]) - xs2(bd[0]))), height: 18 }, "ch-range r" + Math.min(k + 1, 3)));
          });
          var vw = num(it.value) ? Math.max(0, Math.min(xs2(Math.min(it.value, b.max)), xs2(b.max)) - g.x0) : 0;
          if (vw > 0) grp.appendChild(svg("path", { d: barPath(g.x0, yc - 4, vw, 8, 4, "right") }, "ch-val"));
          if (num(it.expected)) { var ex = r2(xs2(it.expected)); grp.appendChild(svg("line", { x1: ex, x2: ex, y1: r2(yc - 12), y2: r2(yc + 12) }, "ch-exp")); }
          grp.appendChild(svg("text", { x: r2(xs2(b.max) + 6), y: r2(yc + 4) }, "ch-vlabel", f2(it.value) + word));
        }
        h.frame.svg.appendChild(grp);
        marks.push({ node: grp, lines: lines, datum: { item: it } });
      });
      h.nav.set(marks);
    }
    h = shell(container, opts, draw);
    h.update = function (x) { prepare(x); draw(); return h; };
    prepare(items);
    draw();
    return h;
  }

  // ---------- histogram (S011): bins given by the server (CHARTS § 3.1); one group = bars, several = overlaid steps ----------
  // data: {edges: [..., null = ∞], groups: [{key, name, slot?, counts?: [per bin], values?: [raw, binned here]}]}
  // opts: xTitle ("minutes"), yTitle ("steps"), fmtBin(edges, i), height, label, empty, onClick({bin, from, to, counts})
  function histogram(container, data, opts) {
    opts = opts || {};
    var edges = [], groups = [], slotOf = slotter(), h;
    function prepare(d) {
      d = d || {};
      edges = d.edges || [];
      groups = (d.groups || []).map(function (gr) {
        return { key: gr.key, name: gr.name || String(gr.key), slot: gr.slot || slotOf(gr.key),
          counts: gr.counts || binCounts(gr.values, edges) };
      });
    }
    function draw() {
      var g = h.frame.size(), marks = [], nb = Math.max(0, edges.length - 1), lab = opts.fmtBin || binLabel;
      var vis = groups.filter(function (gr) { return !h.hidden[gr.key]; });
      clear(h.frame.svg);
      h.toggles(groups);
      var tb = [];
      for (var i = 0; i < nb; i++) tb.push([lab(edges, i)].concat(groups.map(function (gr) { return fmtCount(gr.counts[i] || 0); })));
      h.drawTable(["Bin"].concat(groups.map(function (gr) { return gr.name; })), tb);
      var hi = 0;
      vis.forEach(function (gr) { gr.counts.forEach(function (c) { if (num(c)) hi = Math.max(hi, c); }); });
      if (!nb || !vis.length || !hi) { h.empty(g); h.nav.set([]); return; }
      var ys = scaleLinear().domain([0, hi]).range([g.y0, g.y1]).nice(5), yt = ys.ticks(5).filter(function (v) { return v === Math.round(v); });
      var bins = []; for (i = 0; i < nb; i++) bins.push(i);
      var band = scaleBand().domain(bins).range([g.x0, g.x1]).padding(0.08), bw = band.bandwidth();
      grid(h.frame.svg, ys, g, yt);
      axisLeft(h.frame.svg, ys, g, { ticks: yt, fmt: fmtCount, title: opts.yTitle || "steps" });
      var labW = 10 + 6.6 * bins.reduce(function (m, k) { return Math.max(m, String(lab(edges, k)).length); }, 1);
      var every = Math.max(1, Math.ceil(nb * labW / Math.max(1, g.x1 - g.x0)));
      axisBottom(h.frame.svg, function (k) { return band(k) + bw / 2; }, g, { ticks: bins.filter(function (k) { return k % every === 0; }),
        fmt: function (k) { return lab(edges, k); }, title: opts.xTitle || "minutes" });
      var layer = h.frame.svg.appendChild(svg("g", {}, "ch-hist"));
      if (vis.length === 1) { // filled bars
        var gr = vis[0];
        bins.forEach(function (k) {
          var c = gr.counts[k] || 0, y = ys(c);
          var node = svg("path", { d: c ? barPath(band(k), y, bw, g.y0 - y, 4, "top") : "M" + r2(band(k)) + "," + r2(g.y0 - 1) + "h" + r2(bw) + "v1h-" + r2(bw) + "Z", "data-i": k }, "ch-barm " + slotClass(gr.slot));
          layer.appendChild(node);
          if (c && labelFits(fmtCount(c), bw + 2) && y - g.y1 >= 12) layer.appendChild(svg("text", { x: r2(band(k) + bw / 2), y: r2(y - 4), "text-anchor": "middle" }, "ch-vlabel", fmtCount(c)));
        });
      } else { // overlaid step outlines, one per group; dash differs per group so colour is not the only signal
        vis.forEach(function (gr, j) {
          var d = "M" + r2(band(0) - band.step() * 0.04) + "," + r2(g.y0);
          bins.forEach(function (k) { d += "V" + r2(ys(gr.counts[k] || 0)) + "H" + r2(band(k) + band.step() * 0.96); });
          d += "V" + r2(g.y0);
          layer.appendChild(svg("path", { d: d, "stroke-dasharray": ["", "6 3", "2 2", "8 3 2 3"][j % 4] || null }, "ch-hstep " + slotClass(gr.slot)));
        });
        bins.forEach(function (k) { // invisible full-height hit targets per bin
          layer.appendChild(svg("rect", { x: r2(band(k)), y: g.y1, width: r2(bw), height: r2(g.y0 - g.y1), "data-i": k }, "ch-hit"));
        });
      }
      var hit = layer.querySelectorAll("[data-i]");
      bins.forEach(function (k) {
        var lines = [lab(edges, k) + " " + (opts.xTitle || "minutes")];
        vis.forEach(function (gr) { lines.push((vis.length > 1 || groups.length > 1 ? gr.name + ": " : "") + fmtCount(gr.counts[k] || 0) + " " + (opts.yTitle || "steps")); });
        marks.push({ node: hit[k], lines: lines, datum: { bin: k, from: edges[k], to: edges[k + 1], counts: vis.map(function (gr) { return gr.counts[k] || 0; }) } });
      });
      h.nav.set(marks);
    }
    h = shell(container, opts, draw);
    h.update = function (d) { prepare(d); draw(); return h; };
    prepare(data);
    draw();
    return h;
  }

  // ---------- scatter (S011): linear or log-log, diagonal y = x, marker shape and colour per rung ----------
  // points: [{x, y, rung?, key?, label?, lines?: [tooltip lines]}]; opts: log, diagonal, diagonalLabel, xTitle, yTitle,
  //   fmtX, fmtY, ladder, height, label, empty, onClick({point})
  function scatter(container, points, opts) {
    opts = opts || {};
    var pts = [], groups = [], h, fx = opts.fmtX || fmtNum, fy = opts.fmtY || fmtNum;
    function prepare(list) {
      var seen = {};
      groups = [];
      pts = (list || []).filter(function (p) { return num(p.x) && num(p.y) && (!opts.log || (p.x > 0 && p.y > 0)); }).map(function (p) {
        var k = p.rung || "all";
        if (!seen[k]) { seen[k] = 1; groups.push({ key: k, name: p.rung ? rungName(p.rung) : opts.valueName || "Steps", slot: p.rung ? rungSlot(p.rung, opts.ladder) : 1, shape: p.rung ? rungMarker(p.rung, opts.ladder) : "circle" }); }
        return { x: p.x, y: p.y, g: k, src: p };
      }).sort(function (a, b) { return a.x - b.x || a.y - b.y; });
      var lad = opts.ladder || LADDER;
      groups.sort(function (a, b) { var i = lad.indexOf(a.key), j = lad.indexOf(b.key); return (i < 0 ? 99 : i) - (j < 0 ? 99 : j); });
    }
    function draw() {
      var g = h.frame.size(), marks = [], gmap = {};
      groups.forEach(function (gr) { gmap[gr.key] = gr; });
      clear(h.frame.svg);
      h.toggles(groups);
      h.drawTable(["Point", "Model · effort", opts.xTitle || "x", opts.yTitle || "y"], pts.map(function (p) {
        return [String(p.src.label || p.src.key || ""), p.src.rung || "", fx(p.x), fy(p.y)];
      }));
      var vis = pts.filter(function (p) { return !h.hidden[p.g]; });
      if (!vis.length) { h.empty(g); h.nav.set([]); return; }
      var xl = Math.min.apply(null, vis.map(function (p) { return p.x; })), xh = Math.max.apply(null, vis.map(function (p) { return p.x; }));
      var yl = Math.min.apply(null, vis.map(function (p) { return p.y; })), yh = Math.max.apply(null, vis.map(function (p) { return p.y; }));
      if (opts.diagonal) { xl = yl = Math.min(xl, yl); xh = yh = Math.max(xh, yh); } // same domain: the diagonal sits at 45°
      if (!opts.log) { xl = Math.min(0, xl); yl = Math.min(0, yl); }
      if (!(xh > xl)) xh = opts.log ? xl * 10 : xl + 1;
      if (!(yh > yl)) yh = opts.log ? yl * 10 : yl + 1;
      var mk = opts.log ? scaleLog : scaleLinear;
      var xs = mk().domain([xl, xh]).range([g.x0, g.x1]).nice(5), ys = mk().domain([yl, yh]).range([g.y0, g.y1]).nice(5);
      var xt = xs.ticks(Math.max(2, Math.floor((g.x1 - g.x0) / 80))), yt = ys.ticks(5);
      grid(h.frame.svg, ys, g, yt);
      axisLeft(h.frame.svg, ys, g, { ticks: yt, fmt: fy, title: opts.yTitle });
      axisBottom(h.frame.svg, xs, g, { ticks: xt, fmt: fx, title: opts.xTitle });
      if (opts.diagonal) {
        var dl = Math.max(xs.domain()[0], ys.domain()[0]), dh = Math.min(xs.domain()[1], ys.domain()[1]);
        h.frame.svg.appendChild(svg("line", { x1: r2(xs(dl)), y1: r2(ys(dl)), x2: r2(xs(dh)), y2: r2(ys(dh)) }, "ch-refl"));
        h.frame.svg.appendChild(svg("text", { x: r2(xs(dh)) - 4, y: r2(ys(dh)) + 12, "text-anchor": "end" }, "ch-tick", opts.diagonalLabel || "actual = expected"));
      }
      var layer = h.frame.svg.appendChild(svg("g", {}, "ch-scatter"));
      vis.forEach(function (p, i) {
        var gr = gmap[p.g], node = svg("path", { d: markerPath(gr.shape, xs(p.x), ys(p.y), 4), "data-i": i },
          "ch-pt " + slotClass(gr.slot) + (gr.shape === "ring" ? " is-ring" : ""));
        layer.appendChild(node);
        var lines = p.src.lines || [String(p.src.label || p.src.key || ""), (opts.xTitle || "x") + ": " + fx(p.x), (opts.yTitle || "y") + ": " + fy(p.y)];
        if (!p.src.lines && p.src.rung) lines.splice(1, 0, p.src.rung);
        marks.push({ node: node, lines: lines, datum: { point: p.src } });
      });
      h.nav.set(marks);
    }
    h = shell(container, opts, draw);
    h.update = function (list) { prepare(list); draw(); return h; };
    prepare(points);
    draw();
    return h;
  }

  // ---------- heatmap (S011): days × 24 hours in the display zone, sequential scale (§ 7.2), legend ----------
  // cells: [[UTC day start, UTC hour, n]] (CHARTS § 3.1); opts: tz (minutes), days (28), unit ("steps done"), height,
  //   label, empty, onClick({day, hour, n})
  function heatmap(container, cells, opts) {
    opts = opts || {};
    var raw = [], h;
    function dayText(day) { var d = new Date(day * 1000); return DAYS[d.getUTCDay()] + " " + d.getUTCDate() + " " + MONTHS[d.getUTCMonth()]; }
    function draw() {
      var tz = +opts.tz || 0, cs = shiftCells(raw, tz), unit = opts.unit || "steps done", marks = [];
      var days = [], byKey = {};
      cs.forEach(function (c) { byKey[c[0] + ":" + c[1]] = c[2]; });
      if (cs.length) {
        var last = cs[cs.length - 1][0], first = Math.max(cs[0][0], last - ((opts.days || 28) - 1) * 86400);
        for (var d = first; d <= last; d += 86400) days.push(d);
      }
      var vals = []; days.forEach(function (dd) { for (var hr = 0; hr < 24; hr++) vals.push(byKey[dd + ":" + hr] || 0); });
      var sq = seqScale(vals), tb = [];
      // legend: "none" + each step's range in words + the unit, wrapped into rows that fit the width (375 px, S022)
      var ml = 84, mr = 12, right = Math.max(240, Math.floor(h.frame.wrap.clientWidth) || opts.width || 560) - mr;
      var items = [{ cls: 0, label: "none" }].concat(sq.steps).map(function (s) { return { cls: s.cls, label: s.label, w: 26 + String(s.label).length * 6.6 }; });
      items.push({ cls: null, label: unit + " per hour", w: 4 + (unit + " per hour").length * 6.6 });
      // axis title at the right end of the tick row, or first in the legend when it would run into the 18:00 tick
      var xt = "hour, " + tzLabel(tz), fits = right - xt.length * 6.2 > ml + 18.5 * (right - ml) / 24 + 21;
      if (!fits) items.unshift({ cls: null, label: xt, w: 12 + xt.length * 6.6 });
      var lrow = 0, lxx = ml;
      items.forEach(function (it) { if (lxx > ml && lxx + it.w > right) { lrow++; lxx = ml; } it.x = lxx; it.row = lrow; lxx += it.w; });
      var rowH = 16, legendH = 34 + lrow * 18;
      opts.margin = { l: ml, r: mr, t: 8, b: 22 + legendH };
      if (!opts.fixedHeight) opts.height = Math.max(120, 8 + 22 + legendH + Math.max(1, days.length) * rowH);
      var g = h.frame.size();
      clear(h.frame.svg);
      days.forEach(function (dd) { for (var hr = 0; hr < 24; hr++) { var n = byKey[dd + ":" + hr] || 0; if (n) tb.push([dayText(dd), pad(hr) + ":00", fmtCount(n)]); } });
      h.drawTable(["Day", "Hour (" + tzLabel(tz) + ")", unit], tb);
      if (!days.length || !sq.steps.length) { h.empty(g); h.nav.set([]); return; }
      var cw = (g.x1 - g.x0) / 24, ch = Math.min(rowH, (g.y0 - g.y1) / days.length), layer = h.frame.svg.appendChild(svg("g", {}, "ch-heat"));
      var note = tz % 60 ? " (zone shifted by whole hours)" : "";
      days.forEach(function (dd, r) {
        var y = g.y1 + r * ch;
        if (days.length <= 14 || r % Math.ceil(days.length / 14) === 0 || r === days.length - 1)
          h.frame.svg.appendChild(svg("text", { x: g.x0 - 6, y: r2(y + ch / 2 + 4), "text-anchor": "end" }, "ch-tick", dayText(dd)));
        for (var hr = 0; hr < 24; hr++) {
          var n = byKey[dd + ":" + hr] || 0, node = svg("rect", { x: r2(g.x0 + hr * cw + 1), y: r2(y + 1), width: r2(Math.max(1, cw - 2)), height: r2(Math.max(1, ch - 2)), rx: 2, "data-i": marks.length }, "ch-cell q" + sq.step(n));
          layer.appendChild(node);
          marks.push({ node: node, lines: [dayText(dd) + ", " + pad(hr) + ":00–" + pad((hr + 1) % 24) + ":00 " + tzLabel(tz) + note, fmtCount(n) + " " + unit], datum: { day: dd, hour: hr, n: n } });
        }
      });
      [0, 6, 12, 18].forEach(function (hr) {
        h.frame.svg.appendChild(svg("text", { x: r2(g.x0 + hr * cw + cw / 2), y: g.y0 + 14, "text-anchor": "middle" }, "ch-tick", pad(hr) + ":00"));
      });
      if (fits) h.frame.svg.appendChild(svg("text", { x: r2(g.x1), y: g.y0 + 14, "text-anchor": "end" }, "ch-label", xt));
      items.forEach(function (it) {
        var ly = g.y0 + 26 + it.row * 18;
        if (it.cls === null) { h.frame.svg.appendChild(svg("text", { x: r2(it.x + (it.x > ml ? 4 : 0)), y: ly + 10 }, "ch-label", it.label)); return; }
        h.frame.svg.appendChild(svg("rect", { x: r2(it.x), y: ly, width: 12, height: 12, rx: 2 }, "ch-cell q" + it.cls));
        h.frame.svg.appendChild(svg("text", { x: r2(it.x + 16), y: ly + 10 }, "ch-tick", it.label));
      });
      h.nav.stride = 1;
      h.nav.set(marks);
    }
    opts.fixedHeight = !!opts.height;
    h = shell(container, opts, draw);
    h.update = function (list) { raw = list || []; draw(); return h; };
    h.setTz = function (tz) { opts.tz = tz; draw(); return h; };
    raw = cells || [];
    draw();
    return h;
  }

  // ---------- Gantt timeline (S011): swimlanes, attempt bars by rung, outcome glyphs, retries, escalations, waits, zoom ----------
  // data: {lanes: [{key, name}], attempts: [[lane, start, end|null, rung, outcome, attempt n, step id(, worker)]], waits, now,
  //        workers: [worker ids] (parallel mode: each worker's attempts on its own sub-row of the lane)}
  //   (CHARTS § 5.3); opts: tz, xDomain, minSpan (secs, 300), ladder, laneWidth, label, empty, onClick({attempt, lane}),
  //   onZoom({from, to, zoomed})
  function gantt(container, data, opts) {
    opts = opts || {};
    var lanes = [], atts = [], waits = [], workers = [], now = null, zoom = null, h, sc = null, drag = null, dragged = false, sel = null, resetBtn = null;
    var minSpan = opts.minSpan || 300;
    function stepLab(a) { // opts.stepLabel(id, lane): the step's path (OWNER-UX § 6h, "S013 › S013y › S013y1")
      var s = String(a[6] || "");
      return opts.stepLabel ? opts.stepLabel(s, lanes[a[0]] || {}) || s : s;
    }
    function prepare(d) {
      d = d || {};
      lanes = d.lanes || []; waits = d.waits || []; workers = Array.isArray(d.workers) ? d.workers : []; now = num(d.now) ? d.now : num(opts.now) ? opts.now : Math.floor(Date.now() / 1000);
      atts = (d.attempts || []).filter(function (a) { return num(a[1]); });
    }
    function full() {
      var lo = Infinity, hi = -Infinity;
      atts.forEach(function (a) { lo = Math.min(lo, a[1]); hi = Math.max(hi, num(a[2]) ? a[2] : now); });
      waits.forEach(function (w) { if (num(w.from)) { lo = Math.min(lo, w.from); hi = Math.max(hi, num(w.to) ? w.to : now); } });
      if (!(hi > lo)) return null;
      var pad2 = (hi - lo) * 0.01;
      return [lo - pad2, hi + pad2];
    }
    function setZoom(d) {
      var fd = opts.xDomain || full();
      zoom = d && fd ? clampDomain(d, fd, minSpan) : null;
      draw();
      if (opts.onZoom) opts.onZoom({ from: (zoom || fd || [])[0], to: (zoom || fd || [])[1], zoomed: !!zoom });
    }
    function draw() {
      var tz = +opts.tz || 0, flags = ganttFlags(atts), marks = [], laneW = opts.laneWidth || 130, nl = Math.max(1, lanes.length);
      var per = lanes.map(function () { return []; });
      atts.forEach(function (a, i) { if (per[a[0]]) per[a[0]].push(i); });
      var packs = per.map(function (ids) { return packWorkerLanes(ids.map(function (i) { return [atts[i][1], atts[i][2], atts[i][7] || null]; }), workers, now); });
      var rowH = 14, laneH = packs.map(function (p) { return p.rows * rowH + 10; }), totalH = laneH.reduce(function (s, v) { return s + v; }, 0);
      opts.margin = { l: laneW, r: 16, t: 8, b: 40 };
      if (!opts.fixedHeight) opts.height = Math.max(120, 48 + Math.max(totalH, 30));
      var g = h.frame.size();
      clear(h.frame.svg); clear(h.frame.legend);
      resetBtn = zoom ? h.legendButton("Reset zoom", null, "lc-reset", function () { setZoom(null); }) : null;
      var lad = opts.ladder || LADDER, rungs = []; // rung key (S022): bar colour is never the only signal of the rung
      atts.forEach(function (a) { if (rungs.indexOf(a[3] || "") < 0) rungs.push(a[3] || ""); });
      rungs.sort(function (a, b) { var i = lad.indexOf(a), j = lad.indexOf(b); return (i < 0 ? 99 : i) - (j < 0 ? 99 : j) || (a < b ? -1 : 1); });
      var pv = opts.prov && typeof opts.prov.bar === "function" ? opts.prov : null; // § 23.4: Colour by provider
      if (pv) {
        var stepSeen = {}, stepIds = [];
        atts.forEach(function (a) {
          var sk = ((lanes[a[0]] || {}).key || "") + "|" + a[6];
          if (stepSeen[sk]) return; stepSeen[sk] = 1; stepIds.push((pv.step || pv.bar)(a, lanes[a[0]] || {}));
        });
        provLegend(stepIds, pv.names).forEach(function (r) {
          var k = el("span", "lc-leg lc-static prov-leg prov-s" + r.slot);
          k.setAttribute("data-provider", r.id);
          k.appendChild(el("span", "lc-key lc-key-box")); k.appendChild(doc.createTextNode(r.short + " · " + r.n + " step" + (r.n === 1 ? "" : "s")));
          h.frame.legend.appendChild(k);
        });
        rungs = [];
      }
      rungs.forEach(function (r) {
        var k = el("span", "lc-leg lc-static " + slotClass(rungSlot(r, opts.ladder)));
        k.appendChild(el("span", "lc-key lc-key-box")); k.appendChild(doc.createTextNode(rungName(r)));
        h.frame.legend.appendChild(k);
      });
      var prev = [], seen = {}; // previous attempt of the same step, per attempt (escalated from)
      atts.forEach(function (a, i) { prev[i] = seen[a[6]] || null; seen[a[6]] = a; });
      h.drawTable(["Step", "Lane", "Model · effort", "Start", "End", "Duration", "Attempt", "Outcome"], atts.map(function (a) {
        var o = ganttOutcome(a[4]);
        return [stepLab(a), ((lanes[a[0]] || {}).name || "") + (a[7] ? " · " + a[7] : ""), a[3] || "", formatTime(a[1], tz), num(a[2]) ? formatTime(a[2], tz) : "running",
          fmtDuration((num(a[2]) ? a[2] : now) - a[1]), String(a[5] || 1), o.word];
      }));
      var fd = opts.xDomain || full();
      if (!fd || !atts.length) { h.empty(g); h.nav.set([]); sc = null; return; }
      var xd = zoom || fd, x = scaleTime().tz(tz).domain(xd).range([g.x0, g.x1]);
      sc = { x: x, g: g };
      var nt = Math.max(3, Math.floor((g.x1 - g.x0) / 90)), step = timeStep(xd[1] - xd[0], nt), clipId = h.frame.id + "-clip";
      var defs = h.frame.svg.appendChild(svg("defs", {})), cp = defs.appendChild(svg("clipPath", { id: clipId }));
      cp.appendChild(svg("rect", { x: g.x0, y: g.y1 - 2, width: Math.max(0, g.x1 - g.x0), height: Math.max(0, g.y0 - g.y1 + 4) }));
      h.frame.svg.appendChild(svg("rect", { x: g.x0, y: g.y1, width: Math.max(0, g.x1 - g.x0), height: Math.max(0, g.y0 - g.y1) }, "ch-overlay"));
      var wg = h.frame.svg.appendChild(svg("g", { "clip-path": "url(#" + clipId + ")" }, "ch-waits"));
      var y = g.y1, laneY = [];
      lanes.forEach(function (ln, li) {
        laneY.push(y);
        if (li) h.frame.svg.appendChild(svg("line", { x1: 0, x2: g.x1, y1: r2(y), y2: r2(y) }, "ch-grid"));
        var nm = String(ln.name || ln.key || ""), max = Math.floor((laneW - 10) / 6.4);
        h.frame.svg.appendChild(svg("text", { x: 4, y: r2(y + Math.min(laneH[li], 24) / 2 + 4) }, "ch-tick", nm.length > max ? nm.slice(0, max - 1) + "…" : nm));
        y += laneH[li];
      });
      axisBottom(h.frame.svg, x, g, { ticks: timeTicks(xd[0], xd[1], step, tz), fmt: function (t) { return formatTick(t, step, tz, xd[1] - xd[0]); }, title: "time, " + tzLabel(tz) });
      var bars = h.frame.svg.appendChild(svg("g", { "clip-path": "url(#" + clipId + ")" }, "ch-gantt"));
      per.forEach(function (ids, li) {
        ids.forEach(function (i, k) {
          var a = atts[i], f = flags[i], o = ganttOutcome(a[4]), end = num(a[2]) ? a[2] : now;
          var by = laneY[li] + 5 + packs[li].row[k] * rowH, x0 = x(a[1]), x1 = Math.max(x0 + 2, x(end));
          if (x1 < g.x0 - 20 || x0 > g.x1 + 20) return;
          var slot = rungSlot(a[3], opts.ladder), node = svg("g", { "data-i": marks.length }, "ch-gb");
          var bp = pv ? pv.bar(a, lanes[li] || {}) : "";
          node.appendChild(svg("rect", { x: r2(x0), y: r2(by), width: r2(x1 - x0), height: 10, rx: 2 },
            "ch-gbar " + (pv ? "pv-s" + provInfo(bp, pv.names).slot : slotClass(slot)) + (f.retry ? " is-retry" : "") + (a[4] === "running" ? " is-running" : "")));
          if (f.escalated) node.appendChild(svg("text", { x: r2(x0 - 1), y: r2(by + 9), "text-anchor": "end" }, "ch-glyph warn", "↑"));
          node.appendChild(svg("text", { x: r2(x1 + 2), y: r2(by + 9) }, "ch-glyph " + o.cls, o.glyph));
          bars.appendChild(node);
          var p = prev[i], lines = [stepLab(a) + " · " + ((lanes[li] || {}).name || "") + (a[7] ? " · worker " + a[7] : ""), (a[3] || "unknown rung") + " · attempt " + (a[5] || 1),
            formatTime(a[1], tz) + " → " + (num(a[2]) ? formatTime(a[2], tz) : "now"), fmtDuration(end - a[1]) + " · " + o.glyph + " " + o.word];
          if (pv && bp) lines.push("provider: " + provInfo(bp, pv.names).name);
          if (f.escalated && p) lines.push("↑ escalated from " + p[3]);
          else if (f.retry) lines.push("↻ retry");
          marks.push({ node: node, lines: lines, datum: { attempt: a, lane: lanes[li] } });
        });
      });
      waits.forEach(function (w) {
        if (!num(w.from)) return;
        var to = num(w.to) ? w.to : now, wx0 = Math.max(g.x0, x(w.from)), wx1 = Math.min(g.x1, x(to));
        if (wx1 <= wx0) return;
        var node = svg("rect", { x: r2(wx0), y: g.y1, width: r2(Math.max(1, wx1 - wx0)), height: r2(g.y0 - g.y1), "data-i": marks.length }, "ch-wait");
        wg.appendChild(node);
        marks.push({ node: node, lines: [waitLine(w), formatTime(w.from, tz) + " → " + (num(w.to) ? formatTime(w.to, tz) : "now"), fmtDuration(to - w.from)], datum: { wait: w } });
      });
      sel = h.frame.svg.appendChild(svg("rect", { x: 0, y: g.y1, width: 0, height: r2(g.y0 - g.y1), visibility: "hidden" }, "ch-sel"));
      h.nav.set(marks);
    }
    function toPlot(ev) { var r = h.frame.svg.getBoundingClientRect(); return (ev.clientX - r.left) * (sc.g.w / (r.width || 1)); }
    function onDown(ev) {
      if (!sc || ev.button !== 0) return;
      drag = { x: toPlot(ev) }; dragged = false;
      if (h.frame.svg.setPointerCapture) try { h.frame.svg.setPointerCapture(ev.pointerId); } catch (e) { /* synthetic events */ }
    }
    function onDragMove(ev) {
      if (!drag || !sc || !sel) return;
      var p = toPlot(ev), a = Math.max(sc.g.x0, Math.min(drag.x, p)), b = Math.min(sc.g.x1, Math.max(drag.x, p));
      if (b - a >= 4) { dragged = true; sel.setAttribute("x", r2(a)); sel.setAttribute("width", r2(b - a)); sel.setAttribute("visibility", "visible"); }
    }
    function onUp(ev) {
      if (!drag || !sc) { drag = null; return; }
      var d = zoomFromDrag(sc.x.domain(), [sc.g.x0, sc.g.x1], drag.x, toPlot(ev), minSpan);
      drag = null;
      if (sel) sel.setAttribute("visibility", "hidden");
      if (d && dragged) setZoom(d);
    }
    function onDbl(ev) { ev.preventDefault(); if (zoom) setZoom(null); }
    function onWheel(ev) { // pan sideways while zoomed (horizontal wheel or Shift + wheel)
      if (!zoom || !sc) return;
      var dx = ev.deltaX || (ev.shiftKey ? ev.deltaY : 0);
      if (!dx) return;
      ev.preventDefault();
      var k = (zoom[1] - zoom[0]) / ((sc.g.x1 - sc.g.x0) || 1);
      setZoom([zoom[0] + dx * k, zoom[1] + dx * k]);
    }
    function onKey(ev) { // + / − zoom around the centre, [ ] pan, Escape resets (marks keep ← → Home End Enter)
      if (!sc) return;
      var d = sc.x.domain(), c = (d[0] + d[1]) / 2, s = d[1] - d[0], k = ev.key;
      if (k === "+" || k === "=") setZoom([c - s / 4, c + s / 4]);
      else if (k === "-" || k === "_") { var fd = opts.xDomain || full(); if (fd && s * 2 >= fd[1] - fd[0]) setZoom(null); else setZoom([c - s, c + s]); }
      else if ((k === "[" || k === "]") && zoom) setZoom([d[0] + (k === "]" ? 1 : -1) * s / 4, d[1] + (k === "]" ? 1 : -1) * s / 4]);
      else if (k === "Escape" && zoom) { setZoom(null); ev.stopImmediatePropagation(); }
      else return;
      ev.preventDefault();
    }
    function onClickCap(ev) { if (dragged) { dragged = false; ev.stopImmediatePropagation(); } } // a zoom drag is not a click
    opts.fixedHeight = !!opts.height;
    h = shell(container, opts, draw);
    var s0 = h.frame.svg, extra = [[s0, "pointerdown", onDown], [s0, "pointermove", onDragMove], [s0, "pointerup", onUp],
      [s0, "dblclick", onDbl], [s0, "wheel", onWheel, { passive: false }], [s0, "keydown", onKey, true], [s0, "click", onClickCap, true]];
    extra.forEach(function (l) { l[0].addEventListener(l[1], l[2], l[3]); });
    var baseDestroy = h.destroy;
    h.destroy = function () { extra.forEach(function (l) { l[0].removeEventListener(l[1], l[2], l[3]); }); baseDestroy(); };
    h.update = function (d) { prepare(d); draw(); return h; };
    h.setProv = function (pv) { opts.prov = pv || null; return h; }; // § 23.4: takes effect at the next update or draw
    h.setTz = function (tz) { opts.tz = tz; draw(); return h; };
    h.zoom = function (d) { setZoom(d); return h; };
    prepare(data);
    draw();
    return h;
  }

  // ---------- S012: chart card (§ 6.7): title, Export SVG / CSV, numbers toggle, empty / loading / error ----------
  function download(text, type, name) { // client-side Blob; nothing is sent anywhere
    var url = root.URL.createObjectURL(new root.Blob([text], { type: type })), a = el("a");
    a.href = url; a.download = name;
    doc.body.appendChild(a); a.click(); doc.body.removeChild(a);
    setTimeout(function () { root.URL.revokeObjectURL(url); }, 1000);
  }
  function legendItems(source) { // the chart's HTML legend → [{text, off, fill | stroke + dash}] (computed colours)
    var wrap = source.parentNode, legend = wrap && wrap.querySelector(".lc-legend"), out = [];
    if (!legend) return out;
    Array.prototype.forEach.call(legend.querySelectorAll(".lc-leg"), function (b) {
      if (b.classList.contains("lc-reset")) return;
      var off = b.getAttribute("aria-pressed") === "false", key = b.querySelector(".lc-key");
      var it = { text: b.textContent + (off ? " (hidden)" : ""), off: off };
      if (!key) { out.push(it); return; }
      var cs = root.getComputedStyle(key), bgc = cs.getPropertyValue("background-color");
      if (bgc && !/^(transparent|rgba\(0, 0, 0, 0\))$/.test(bgc)) it.fill = bgc;
      else {
        var st = cs.getPropertyValue("border-top-style");
        it.stroke = cs.getPropertyValue("border-top-color");
        it.width = parseFloat(cs.getPropertyValue("border-top-width")) || 2;
        it.dash = st === "dashed" ? "6 4" : st === "dotted" ? "2 3" : null;
      }
      out.push(it);
    });
    return out;
  }
  // The exported file is self-describing (§ 6.7): title on top, the chart, then its legend entries in words.
  function exportSVG(source, name, title) {
    var copy = source.cloneNode(true), box = source.viewBox && source.viewBox.baseVal, c = colors();
    inlineStyles(source, copy, function (e) { return root.getComputedStyle(e); });
    copy.removeAttribute("class"); copy.removeAttribute("tabindex"); copy.removeAttribute("aria-describedby");
    var w = (box && box.width) || +source.getAttribute("width") || 560, h = (box && box.height) || +source.getAttribute("height") || 240;
    var font = root.getComputedStyle(source).getPropertyValue("font-family") || "sans-serif";
    var top = title ? 24 : 0, lay = legendLayout(legendItems(source), w), out = svg("svg", {
      width: w, height: top + h + lay.height, viewBox: "0 0 " + w + " " + (top + h + lay.height),
      role: "img", "aria-label": copy.getAttribute("aria-label"), "font-family": font });
    out.appendChild(svg("rect", { x: 0, y: 0, width: w, height: top + h + lay.height, fill: c.surface }));
    if (title) out.appendChild(svg("text", { x: 8, y: 17, "font-size": 13, "font-weight": 600, fill: c.text }, null, title));
    copy.setAttribute("x", 0); copy.setAttribute("y", top); copy.removeAttribute("role");
    out.appendChild(copy);
    lay.items.forEach(function (it) {
      var y = top + h + it.y, g = out.appendChild(svg("g", it.off ? { opacity: 0.45 } : {}));
      if (it.fill) g.appendChild(svg("rect", { x: it.x, y: y - 5, width: 10, height: 10, rx: 2, fill: it.fill }));
      else if (it.stroke) g.appendChild(svg("line", { x1: it.x, x2: it.x + 14, y1: y, y2: y, stroke: it.stroke, "stroke-width": it.width, "stroke-dasharray": it.dash }));
      g.appendChild(svg("text", { x: it.x + 20, y: y + 4, "font-size": 11, fill: it.off ? c.muted : c.text }, null, it.text));
    });
    download(new root.XMLSerializer().serializeToString(out), "image/svg+xml", name);
  }
  function exportCSV(rows, name) { download(csvText(rows), "text/csv;charset=utf-8", name); }
  function tableRows(container) { // the charts' hidden tables carry the exported data (§ 6.5); blank line between charts
    var out = [];
    Array.prototype.forEach.call(container.querySelectorAll(".lc > table"), function (t, i) {
      if (i) out.push([]);
      Array.prototype.forEach.call(t.rows, function (r) {
        out.push(Array.prototype.map.call(r.cells, function (c) { return c.textContent; }));
      });
    });
    return out;
  }
  // opts: id (panel id: key of the numbers state), title, subtitle, table (the panel's own table element, shown
  //   instead of the chart; without it the charts' hidden table is shown), toggle (false: no numbers button),
  //   name (export file name, default the title), csv() → rows (default: the hidden tables).
  // Draw charts into `.body`.
  function chartCard(container, opts) {
    opts = opts || {};
    var ext = opts.table || null, store = null, state = null;
    try { store = root.localStorage; } catch (e) { /* blocked */ }
    var on = opts.toggle !== false && numbersGet(store, opts.id);
    var card = el("figure", "lc-card" + (ext ? "" : " own-table")), cap = el("figcaption", "lc-cap"), head = el("div", "lc-head");
    head.appendChild(el("span", "lc-title", opts.title || "Chart"));
    if (opts.subtitle) head.appendChild(el("span", "lc-sub", opts.subtitle));
    cap.appendChild(head);
    var actions = cap.appendChild(el("div", "lc-actions"));
    function button(text, label, fn) {
      var b = actions.appendChild(el("button", "lc-btn", text));
      b.type = "button";
      if (label) b.setAttribute("aria-label", label + ": " + (opts.title || "chart"));
      b.addEventListener("click", fn);
      return b;
    }
    var body = el("div", "lc-body"), note = el("p", "lc-state");
    note.hidden = true;
    card.appendChild(cap); card.appendChild(note); card.appendChild(body);
    var name = opts.name || opts.title;
    var bSvg = button("Export SVG", "Export SVG", function () {
      Array.prototype.forEach.call(body.querySelectorAll(".lc-svg"), function (s, i) {
        exportSVG(s, exportName(i ? name + " " + (i + 1) : name, "svg"), opts.title);
      });
    });
    var bCsv = button("Export CSV", "Export CSV", function () { exportCSV(opts.csv ? opts.csv() : tableRows(body), exportName(name, "csv")); });
    var bNum = opts.toggle === false ? null : button("", null, function () {
      on = !on; numbersSet(store, opts.id, on); tooltip(null); apply();
    });
    function apply() {
      var swapped = !!(ext && on); // the panel's table replaces the chart and its states
      card.classList.toggle("is-numbers", on);
      body.hidden = swapped || state !== null;
      note.hidden = swapped || state === null;
      if (ext) ext.hidden = !on;
      bSvg.disabled = bCsv.disabled = state !== null;
      if (bNum) { bNum.textContent = on ? "Show chart" : "Show numbers"; bNum.setAttribute("aria-pressed", on ? "true" : "false"); }
    }
    function setState(kind, text) {
      state = kind;
      note.className = "lc-state" + (kind ? " is-" + kind : "");
      note.setAttribute("role", kind === "error" ? "alert" : "status");
      note.textContent = text;
      apply();
    }
    var h = { el: card, body: body };
    h.empty = function (reason) { setState("empty", "No data yet." + (reason ? " " + reason : "")); return h; };
    h.loading = function () { setState("loading", "Loading…"); return h; };
    h.error = function (message) { setState("error", "Chart failed: " + message); return h; };
    h.ready = function () { setState(null, ""); return h; };
    h.destroy = function () { // the caller destroys its charts first
      if (ext) ext.hidden = false;
      if (card.parentNode) card.parentNode.removeChild(card);
    };
    apply();
    container.appendChild(card);
    return h;
  }

  api.svg = svg; api.el = el; api.colors = colors; api.tooltip = tooltip; api.frame = frame;
  api.axisLeft = axisLeft; api.axisBottom = axisBottom; api.grid = grid; api.line = line; api.area = area;
  api.bar = bar; api.donut = donut; api.bullet = bullet;
  function provBadge(step, names, state) { // the web badge: a chip with the slot's colour class, its tooltip and aria-label
    var t = provText(step, names);
    if (!t) return null;
    var b = el("span", "prov prov-s" + provInfo(step.provider, names).slot, t);
    b.tabIndex = 0; b.title = provTip(step, names, state).join("\n"); b.setAttribute("aria-label", provAria(step, names));
    b.setAttribute("data-provider", step.provider);
    return b;
  }
  api.provBadge = provBadge;
  api.histogram = histogram; api.scatter = scatter; api.heatmap = heatmap; api.gantt = gantt;
  api.chartCard = chartCard; api.exportSVG = exportSVG; api.exportCSV = exportCSV;
  api.liveCount = function () { return liveCharts.length; };
  return api;
});
