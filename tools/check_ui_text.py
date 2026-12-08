#!/usr/bin/env python3
"""Check new and changed screen text against the plain-language rule.

  python3 tools/check_ui_text.py                    check new or changed entries; exit 1 when one has an error
  python3 tools/check_ui_text.py --all              report every entry (old ones too); never fails
  python3 tools/check_ui_text.py --json             print the findings as JSON
  python3 tools/check_ui_text.py --update-baseline  accept today's text: write tools/ui_text_baseline.json

What it reads (Loopster's own text that people see):
- kit/controls.py: each setting of CATALOGUE (its `label` and the what, when, effect and caution of its `help`)
  and ACTION_HELP (what, when, effect, caution);
- kit/web/tips.js: the r(...) records of PAGE;
- kit/web/explain.js: the caption and the "how to read" lines of each chart in CHART_TEXT.

Only entries that are new or changed since the baseline are checked (the baseline holds a SHA-256 of each
entry id and of each id with its text), so text written before the rule is accepted as it is.

Errors: a step id (S012), a spec reference (§, OWNER-UX, FEATURES), a repository path (kit/web/app.js), a
`what` that only repeats the name, a new setting without a `label` of 2-4 everyday words.
Warning: a sentence over 25 words.
Standard library only.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys

sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(ROOT, "tools", "ui_text_baseline.json")
TEXT_FIELDS = ("what", "when", "effect", "caution")
MAX_WORDS = 25

STEP_ID = re.compile(r"\bS\d{3}[a-z0-9]*\b")
SPEC_REF = re.compile(r"§|\bOWNER-UX\b|\bFEATURES\b")
PATH = re.compile(r"(?<![\w/.])(?:\.{0,2}/)?(?:[\w.-]+/)+[\w.-]*\.(?:py|sh|ps1|js|mjs|css|html|md|json|conf|log|txt)\b"
                  r"|(?<![\w/])(?:kit|loop|loopster|docs|tools|skills|claude-md)/[\w./-]+")
WORD = re.compile(r"[A-Za-z0-9']+")
FILLER = {"the", "a", "an", "of", "to", "for", "this", "that", "sets", "set", "setting", "is", "it", "and", "or",
          "on", "in", "loopster", "key", "value", "option", "button", "opens", "shows", "control", "panel",
          "action", "page"}


# ---------- collecting ----------

def _entry(eid, text, kind, name, field):
    return {"id": eid, "text": text, "kind": kind, "name": name, "field": field}


def collect_python(catalogue, action_help):
    """Entries of the settings catalogue and the action help records."""
    out = []
    for key, spec in catalogue.items():
        label = spec.get("label") or ""
        out.append(_entry(f"catalogue:{key}", key, "catalogue-key", key, "key"))
        if label:
            out.append(_entry(f"catalogue:{key}.label", label, "catalogue", key, "label"))
        for f in TEXT_FIELDS:
            t = (spec.get("help") or {}).get(f) or ""
            if t:
                out.append(_entry(f"catalogue:{key}.{f}", t, "catalogue", key, f))
    for name, rec in action_help.items():
        for f in TEXT_FIELDS:
            t = rec.get(f) or ""
            if t:
                out.append(_entry(f"action:{name}.{f}", t, "action", name, f))
    return out


def _js_strings(src, i, stop):
    """Parse JS from src[i] up to the closing `stop` bracket at depth 0. Returns (args, end): args is a list of
    the top-level comma-separated arguments, each the concatenation of its string literals."""
    args, cur, depth = [], [], 0
    n = len(src)
    while i < n:
        c = src[i]
        if c in "\"'":
            j, buf = i + 1, []
            while j < n and src[j] != c:
                if src[j] == "\\" and j + 1 < n:
                    buf.append({"n": "\n", "t": "\t"}.get(src[j + 1], src[j + 1]))
                    j += 2
                    continue
                buf.append(src[j])
                j += 1
            cur.append("".join(buf))
            i = j + 1
            continue
        if src.startswith("//", i):
            i = src.find("\n", i)
            i = n if i < 0 else i
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0 and c == stop:
                args.append("".join(cur))
                return args, i + 1
            depth -= 1
        elif c == "," and depth == 0:
            args.append("".join(cur))
            cur = []
        i += 1
    args.append("".join(cur))
    return args, n


def _block(src, marker):
    """The text of the object literal that follows `marker` (`var PAGE = {`), braces matched."""
    i = src.find(marker)
    if i < 0:
        return ""
    start = i + len(marker)
    depth, j, n = 1, start, len(src)
    while j < n and depth:
        c = src[j]
        if c in "\"'":
            j += 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
        elif src.startswith("//", j):
            j = src.find("\n", j)
            j = n if j < 0 else j
            continue
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        j += 1
    return src[start:j - 1]


def collect_tips(src):
    """Entries of the PAGE records r(what, effect, when, caution) in tips.js."""
    body, out = _block(src, "var PAGE = {"), []
    for m in re.finditer(r"\"([^\"]+)\"\s*:\s*r\(", body):
        args, _ = _js_strings(body, m.end(), ")")
        for f, t in zip(("what", "effect", "when", "caution"), args):
            if t.strip():
                out.append(_entry(f"tips:{m.group(1)}.{f}", t, "tips", m.group(1), f))
    return out


def collect_explain(src):
    """Entries of CHART_TEXT in explain.js: each chart's caption and its how-to-read lines."""
    body, out = _block(src, "var CHART_TEXT = {"), []
    slots = list(re.finditer(r"^\s{0,6}\"([\w-]+)\"\s*:\s*\{", body, re.M))
    for k, m in enumerate(slots):
        part = body[m.end(): slots[k + 1].start() if k + 1 < len(slots) else len(body)]
        slot = m.group(1)
        c = re.search(r"\bcaption\s*:\s*", part)
        if c:
            args, _ = _js_strings(part + ",}", c.end(), "}")
            if args and args[0].strip():
                out.append(_entry(f"explain:{slot}.caption", args[0], "explain", slot, "caption"))
        h = re.search(r"\bhowToRead\s*:\s*\[", part)
        if h:
            args, _ = _js_strings(part, h.end(), "]")
            for n, t in enumerate(a for a in args if a.strip()):
                out.append(_entry(f"explain:{slot}.howToRead.{n}", t, "explain", slot, "howToRead"))
    return out


def _load_controls(root):
    saved_env, saved_path = dict(os.environ), list(sys.path)
    try:
        sys.path.insert(0, os.path.join(root, "kit"))
        spec = importlib.util.spec_from_file_location("controls_ui_text", os.path.join(root, "kit", "controls.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        sys.path[:] = saved_path


def _read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as fh:
        return fh.read()


def collect(root=ROOT):
    c = _load_controls(root)
    return (collect_python(c.CATALOGUE, c.ACTION_HELP) + collect_tips(_read(root, "kit/web/tips.js"))
            + collect_explain(_read(root, "kit/web/explain.js")))


# ---------- checking ----------

def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_baseline(entries):
    """The accepted state: the digest of each entry id, and of each id with its text. Plain digests only: an
    `"<id>": "<hex>"` mapping looks like a leaked key to secret scanners when the id names a token setting."""
    return {"ids": {digest(e["id"]) for e in entries},
            "texts": {digest(e["id"] + "\n" + e["text"]) for e in entries}}


def _name_words(name):
    return {w.lower() for w in WORD.findall(name.split(":")[-1].replace("_", " ").replace("-", " "))}


def problems_of(entry, labels):
    """(errors, warnings) of one entry. labels: setting key -> its label (for the `what` repeat check)."""
    errors, warnings = [], []
    text, kind = entry["text"], entry["kind"]
    if kind == "catalogue-key":
        return errors, warnings
    if STEP_ID.search(text):
        errors.append("names a step id (" + STEP_ID.search(text).group(0) + ")")
    if SPEC_REF.search(text):
        errors.append("names a spec reference (" + SPEC_REF.search(text).group(0) + ")")
    if PATH.search(text):
        errors.append("names a repository path (" + PATH.search(text).group(0) + ")")
    if entry["field"] == "label":
        words = text.split()
        if not 2 <= len(words) <= 4 or re.search(r"[_=/]|\b[A-Z]{2,}_", text):
            errors.append("a label is 2-4 everyday words")
        return errors, warnings
    if entry["field"] == "what":
        own = _name_words(entry["name"]) | _name_words(labels.get(entry["name"], ""))
        words = {w.lower() for w in WORD.findall(text)} - FILLER
        if not words or words <= own:
            errors.append("the `what` only repeats the name")
    for sentence in re.split(r"(?<=[.!?;:])\s+", text):
        n = len(WORD.findall(sentence))
        if n > MAX_WORDS:
            warnings.append(f"a sentence of {n} words (over {MAX_WORDS})")
    return errors, warnings


def check(entries, baseline, all_entries=False):
    """Findings for new or changed entries (every entry with all_entries). baseline: make_baseline()."""
    labels = {e["name"]: e["text"] for e in entries if e["kind"] == "catalogue" and e["field"] == "label"}
    findings = []
    for e in entries:
        if digest(e["id"] + "\n" + e["text"]) in baseline.get("texts", ()):
            status = "old"
        else:
            status = "changed" if digest(e["id"]) in baseline.get("ids", ()) else "new"
        if status == "old" and not all_entries:
            continue
        errors, warnings = problems_of(e, labels)
        if e["kind"] == "catalogue-key" and status == "new" and e["name"] not in labels:
            errors.append("a new setting needs a `label` (2-4 everyday words)")
        if errors or warnings:
            findings.append({"id": e["id"], "status": status, "errors": errors, "warnings": warnings,
                             "text": e["text"]})
    return findings


def load_baseline(path=BASELINE):
    if not os.path.exists(path):
        return {"ids": set(), "texts": set()}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return {"ids": set(data.get("ids", [])), "texts": set(data.get("texts", []))}


def write_baseline(entries, path=BASELINE):
    b = make_baseline(entries)
    data = {"about": "Screen text accepted as it is (tools/check_ui_text.py --update-baseline): SHA-256 of each "
                     "entry id, and of each id with its text. Only new or changed entries are checked.",
            "ids": sorted(b["ids"]), "texts": sorted(b["texts"])}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False, sort_keys=False)
        fh.write("\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check new and changed screen text against the plain-language rule.")
    ap.add_argument("--all", action="store_true", help="report every entry, old ones too; never fails")
    ap.add_argument("--json", action="store_true", help="print the findings as JSON")
    ap.add_argument("--update-baseline", action="store_true", help="write the baseline from today's text")
    ap.add_argument("--root", default=ROOT, help=argparse.SUPPRESS)
    ap.add_argument("--baseline", default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    path = args.baseline or os.path.join(args.root, "tools", "ui_text_baseline.json")
    entries = collect(args.root)
    if args.update_baseline:
        write_baseline(entries, path)
        print(f"check_ui_text: baseline written, {len(entries)} entries")
        return 0
    findings = check(entries, load_baseline(path), all_entries=args.all)
    n_err = sum(1 for f in findings if f["errors"])
    n_warn = sum(1 for f in findings if f["warnings"])
    if args.json:
        print(json.dumps({"entries": len(entries), "errors": n_err, "warnings": n_warn, "findings": findings},
                         indent=1, ensure_ascii=False))
    else:
        for f in findings:
            for msg in f["errors"]:
                print(f"error: {f['id']} ({f['status']}): {msg}")
            for msg in f["warnings"]:
                print(f"warning: {f['id']} ({f['status']}): {msg}")
        print(f"check_ui_text: {len(entries)} entries, {n_err} with errors, {n_warn} with warnings")
    return 1 if n_err and not args.all else 0


if __name__ == "__main__":
    sys.exit(main())
