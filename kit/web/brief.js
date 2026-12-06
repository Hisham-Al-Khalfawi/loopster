"use strict";
/* The brief dialog's content (FEATURES § 15.5, 4.2 S032): a program's brief read only, from GET /api/brief.
   build(doc, data) returns one <div>: the build line; the sources table (key, path, part, state; stale and
   missing rows marked); the shared part; each topic as a collapsible <details> block, the current step's topic
   open; the not-applicable list. Every text goes in with textContent as preformatted text, never as HTML.
   Plain script, no library; browser: window.LoopBrief, Node tests: module.exports. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.LoopBrief = api;
})(typeof window !== "undefined" ? window : this, function () {
  function el(doc, tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function pre(doc, text) { return el(doc, "pre", "brief-text", text || ""); }

  function title(data) {
    return "Brief · " + ((data && data.slug) || "program") + (data && data.state === "stale" ? " (stale)" : "");
  }

  function build(doc, data) {
    var box = el(doc, "div", "brief-view");
    if (!data || data.unsupported) {
      box.appendChild(el(doc, "p", "muted", "No brief view: " + ((data && data.unsupported) || "no data") + "."));
      return box;
    }
    var head = (data.file || "") + (data.built ? " · " + data.built : "");
    box.appendChild(el(doc, "p", "muted brief-built", head));
    if (data.state === "stale") {
      box.appendChild(el(doc, "p", "brief-stale", "Stale: " + (data.stale || []).join(", ") +
        " changed since the brief was built; workers read the changed lines too."));
    }
    var srcs = data.sources || [];
    if (srcs.length) {
      var t = el(doc, "table", "brief-sources"), hr = el(doc, "tr");
      ["Source", "Path", "Part", "State"].forEach(function (h) { hr.appendChild(el(doc, "th", null, h)); });
      t.appendChild(hr);
      srcs.forEach(function (s) {
        var tr = el(doc, "tr", s.state === "fresh" ? null : "brief-" + (s.state === "missing" ? "missing" : "stale"));
        [s.key, s.path, s.part, s.state === "stale" ? "stale ⚠" : s.state].forEach(function (v) { tr.appendChild(el(doc, "td", null, v)); });
        t.appendChild(tr);
      });
      box.appendChild(t);
    }
    box.appendChild(el(doc, "h4", null, "Shared part"));
    box.appendChild(pre(doc, data.shared));
    (data.topics || []).forEach(function (tp) {
      var d = el(doc, "details", "brief-topic");
      if (tp.id === data.current_topic) d.setAttribute("open", "");
      d.appendChild(el(doc, "summary", null, "Topic " + tp.id + " — " + (tp.title || "") + (tp.id === data.current_topic ? " (current step)" : "")));
      d.appendChild(pre(doc, tp.text));
      box.appendChild(d);
    });
    box.appendChild(el(doc, "h4", null, "Not applicable"));
    box.appendChild(pre(doc, (data.not_applicable || []).join("\n") || "none"));
    return box;
  }

  return { build: build, title: title };
});
