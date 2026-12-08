#!/usr/bin/env python3
"""Check the user documentation: README.md and the public pages under docs/.

  python3 tools/check_docs.py            run every check; print each problem; exit 1 when there is one
  python3 tools/check_docs.py --no-gen   skip the generated-reference checks (gen_cli_ref, gen_controls_ref)
  python3 tools/check_docs.py --strict   also fail on a missing PENDING file, a coverage gap or a plain-language error
  python3 tools/check_docs.py --verbose  list every long sentence and long paragraph (otherwise one count line)
  python3 tools/check_docs.py --list     print the pages that are checked and exit

Checks:
1. Every relative link in README.md and docs/*.md points to a file that exists, and its #anchor (if any) to a
   heading of that page (GitHub's anchor rules). Links inside code blocks and inline code are ignored;
   http(s), mailto and pure in-page links are checked for the anchor only.
2. Every image (`![alt](path)` and `<img src>` / `<source srcset>`) exists.
3. Every required page exists (REQUIRED below).
4. Every how-to section (a `## ` heading whose body has a ```bash block) also has a ```powershell block, or a
   sentence that says it is "only on" one system.
5. Unless --no-gen: `tools/gen_cli_ref.py --check` and `tools/gen_controls_ref.py --check` pass (the generated
   parts of cli.md and controls.md are up to date).
6. `tools/check_ui_text.py` passes: new or changed screen text follows the plain-language rule (one summary line).
7. Coverage: every controls catalogue key, every `loopster` subcommand (written `loopster <cmd>`) and every token
   permission is named somewhere in README.md or docs/ (code blocks count). A gap is a warning; --strict: a problem.
8. Plain language: a step id (S012) or a spec reference (§, OWNER-UX, FEATURES) in the text a reader sees is an
   error (a warning without --strict); code, inline code, link targets, HTML comments and the section between
   `names: old-begin` and `names: old-end` are not read. Sentences over 30 words and paragraphs over 6 sentences
   are warnings (counted; --verbose lists them).

Pages checked: README.md and every docs/*.md at the top level of docs/ except the internal ones (INTERNAL).
Standard library only; Linux, macOS and Windows.
"""
import argparse
import os
import re
import subprocess
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Pages every release must have (README, the docs home page and the user guide).
REQUIRED = [
    "README.md", "docs/README.md", "docs/install.md", "docs/concepts.md", "docs/claude-code.md", "docs/cli.md",
    "docs/web-dashboard.md", "docs/terminal-dashboard.md", "docs/controls.md", "docs/configuration.md",
    "docs/writing-programs.md", "docs/autostart.md", "docs/sandbox.md", "docs/verification.md",
    "docs/plan-checker.md", "docs/undo.md", "docs/security.md", "docs/troubleshooting.md",
    "docs/alternatives.md", "docs/glossary.md",
]
# Top-level docs pages that are not part of the public documentation (not exported).
INTERNAL = {"docs/lean-workers.md", "docs/never-stop.md"}
# Repository files that the docs link to before they are written: a missing one is a warning, not a problem
# (--strict makes it a problem). Empty once they exist.
PENDING = set()

FENCE = re.compile(r"^\s*(```|~~~)")
LINK = re.compile(r"(!?)\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
HTML_SRC = re.compile(r"""<(?:img|source)\b[^>]*?\b(?:src|srcset)\s*=\s*["']([^"']+)["']""", re.I)
HTML_HREF = re.compile(r"""<a\b[^>]*?\bhref\s*=\s*["']([^"']+)["']""", re.I)
INLINE_CODE = re.compile(r"`+[^`]*`+")
ONLY_ON = re.compile(r"\bonly on\b", re.I)


def pages():
    out = ["README.md"]
    docs = os.path.join(ROOT, "docs")
    for name in sorted(os.listdir(docs)):
        rel = "docs/" + name
        if name.endswith(".md") and rel not in INTERNAL and os.path.isfile(os.path.join(docs, name)):
            out.append(rel)
    return out


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def slug(text):
    """GitHub's heading anchor: lower case, markup and punctuation dropped, spaces to hyphens."""
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links keep their text
    text = text.replace("`", "").strip().lower()
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        if ch in "-_" or cat[0] in "LN" or cat == "Mn":
            out.append(ch)
        elif ch == " ":
            out.append("-")
    return "".join(out)


def split_lines(text):
    """Yield (line number, line, in_code) for every line; fence lines count as code."""
    in_code = False
    for n, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            yield n, line, True
            in_code = not in_code
            continue
        yield n, line, in_code


def anchors(text):
    seen = {}
    out = set()
    for _, line, code in split_lines(text):
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if code or not m:
            continue
        base = slug(m.group(2))
        k = seen.get(base, 0)
        out.add(base if k == 0 else f"{base}-{k}")
        seen[base] = k + 1
    for m in re.finditer(r"""<a\s+(?:name|id)\s*=\s*["']([^"']+)["']""", text):
        out.add(m.group(1))
    return out


_anchor_cache = {}


def page_anchors(rel):
    if rel not in _anchor_cache:
        _anchor_cache[rel] = anchors(read(rel))
    return _anchor_cache[rel]


def check_links(rel, text, problems, warnings=None, strict=True):
    here = os.path.dirname(rel)
    for n, line, code in split_lines(text):
        if code:
            continue
        clean = INLINE_CODE.sub("", line)
        targets = [(m.group(1) == "!", m.group(2)) for m in LINK.finditer(clean)]
        targets += [(True, u.split()[0]) for m in HTML_SRC.finditer(clean) for u in m.group(1).split(",")]
        targets += [(False, m.group(1)) for m in HTML_HREF.finditer(clean)]
        for is_image, url in targets:
            where = f"{rel}:{n}"
            if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I):  # http:, https:, mailto: …
                continue
            path, _, frag = url.partition("#")
            if not path:  # in-page anchor
                if frag and frag not in page_anchors(rel):
                    problems.append(f"{where}: no heading for anchor #{frag}")
                continue
            target = os.path.normpath(os.path.join(here, path)).replace(os.sep, "/")
            full = os.path.join(ROOT, target)
            if not os.path.exists(full):
                if not strict and target in PENDING and warnings is not None:
                    warnings.append(f"{where}: link target not written yet: {url}")
                    continue
                problems.append(f"{where}: {'image' if is_image else 'link'} target missing: {url}")
                continue
            if frag and target.endswith(".md") and os.path.isfile(full):
                if frag not in page_anchors(target):
                    problems.append(f"{where}: {target} has no heading for anchor #{frag}")


def check_howto(rel, text, problems):
    sections = []  # [heading, line, body lines, fence languages]
    cur = None
    for n, line, code in split_lines(text):
        if not code and line.startswith("## "):
            cur = [line[3:].strip(), n, [], set()]
            sections.append(cur)
            continue
        if cur is None:
            continue
        m = FENCE.match(line)
        if m and code:
            lang = line.strip()[3:].strip().lower()
            if lang:
                cur[3].add(lang)
        if not code:
            cur[2].append(line)
    for head, n, body, langs in sections:
        if "bash" in langs and not ({"powershell", "pwsh", "ps1"} & langs):
            if not any(ONLY_ON.search(l) for l in body):
                problems.append(f"{rel}:{n}: section '{head}' has a bash block but no PowerShell block "
                                "and no 'only on' sentence")


def run_generator(script, problems):
    path = os.path.join(ROOT, "tools", script)
    if not os.path.exists(path):
        problems.append(f"tools/{script}: missing")
        return
    r = subprocess.run([sys.executable, "-B", path, "--check"], cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
        problems.append(f"tools/{script} --check failed: " + " | ".join(tail))


def run_ui_text(problems):
    """tools/check_ui_text.py: print its summary line; its errors count as one problem."""
    path = os.path.join(ROOT, "tools", "check_ui_text.py")
    if not os.path.exists(path):
        problems.append("tools/check_ui_text.py: missing")
        return
    r = subprocess.run([sys.executable, "-B", path], cwd=ROOT, capture_output=True, text=True)
    lines = (r.stdout + r.stderr).strip().splitlines()
    print(lines[-1] if lines else "check_ui_text: no output")
    if r.returncode != 0:
        problems.append("tools/check_ui_text.py failed: run it for the entries with errors")


def product_names():
    """What the docs must name: every controls catalogue key, `loopster` subcommand and token permission."""
    for sub in ("kit", os.path.join("kit", "engine")):
        p = os.path.join(ROOT, sub)
        if p not in sys.path:
            sys.path.insert(0, p)
    import cli  # noqa: E402  (kit/engine/cli.py)
    import controls  # noqa: E402  (kit/controls.py)
    import permissions  # noqa: E402  (kit/engine/permissions.py)
    return {"setting": list(controls.CATALOGUE), "command": [s.name for s in cli.SUBCOMMANDS],
            "permission": list(permissions.ids())}


def check_coverage(text, names):
    """[(kind, name)] not named in text. Code blocks count (an example names a thing); a command counts only as
    `loopster <cmd>` (or `loopster.ps1 <cmd>`), because the generated help lists the bare names."""
    gaps = []
    for kind, items in names.items():
        for name in items:
            if kind == "command":
                pat = r"\bloopster(?:\.ps1|\.cmd)? " + re.escape(name) + r"(?![\w-])"
            else:
                pat = r"(?<![\w.-])" + re.escape(name) + r"(?![\w-]|\.\w)"
            if not re.search(pat, text):
                gaps.append((kind, name))
    return gaps


STEP_ID = re.compile(r"\bS\d{3}[a-z]{0,2}\d{0,2}\b")
SPEC_REF = re.compile(r"§|\bOWNER-UX\b|\bFEATURES(?:\.md)?\b")
LINK_TEXT = re.compile(r"!?\[((?:[^\[\]]|\[[^\]]*\])*)\]\([^)]*\)")
HTML_COMMENT = re.compile(r"<!--.*?-->")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9\"'(\[*_])")
LONG_SENTENCE = 30  # words; more is a warning
LONG_PARAGRAPH = 6  # sentences; more is a warning


def _sentences(text):
    return [s for s in SENTENCE_END.split(text.strip()) if s.strip()]


def check_plain(rel, text):
    """Plain-language check of one page -> (errors, warnings). Errors: a step id or a spec reference in the text a
    reader sees (code, inline code, link targets, HTML comments, headings' ids and the old-names section are not
    read). Warnings: a sentence over LONG_SENTENCE words, a paragraph over LONG_PARAGRAPH sentences."""
    errors, warnings = [], []
    para, start, old = [], 0, False

    def end_para():
        if para:
            sents = _sentences(" ".join(para))
            if len(sents) > LONG_PARAGRAPH:
                warnings.append(f"{rel}:{start}: paragraph of {len(sents)} sentences (more than {LONG_PARAGRAPH})")
            for s in sents:
                words = len(s.split())
                if words > LONG_SENTENCE:
                    warnings.append(f"{rel}:{start}: sentence of {words} words: {s[:60]}…")
        para.clear()

    for n, line, code in split_lines(text):
        if "names: old-begin" in line:
            old = True
        if old:
            if "names: old-end" in line:
                old = False
            end_para()
            continue
        if code:
            end_para()
            continue
        s = HTML_COMMENT.sub("", line)
        s = INLINE_CODE.sub("", s)
        s = LINK_TEXT.sub(lambda m: m.group(1), s)
        s = HTML_HREF.sub("", s)
        stripped = s.strip()
        if not stripped or stripped.startswith("<"):
            end_para()
            continue
        m = STEP_ID.search(s)
        if m:
            errors.append(f"{rel}:{n}: step id '{m.group(0)}' in the page text (write it as `{m.group(0)}` when it "
                          "is an example value, or leave it out)")
        m = SPEC_REF.search(s)
        if m:
            errors.append(f"{rel}:{n}: spec reference '{m.group(0)}' in the page text (say what it means instead)")
        if stripped.startswith(("|", "#")):  # tables and headings: ids and references only, no sentence counts
            end_para()
            continue
        if LIST_ITEM.match(s) or stripped.startswith(">"):
            end_para()
            s = LIST_ITEM.sub("", s.lstrip("> "))
        if not para:
            start = n
        para.append(s.strip())
    end_para()
    return errors, warnings


def report_gaps(gaps, problems, warnings, strict):
    """Coverage and plain-language errors: problems under --strict, warnings otherwise."""
    (problems if strict else warnings).extend(gaps)


def main():
    ap = argparse.ArgumentParser(description="Check README.md and docs/*.md: links, anchors, images, "
                                 "required pages, both OS forms, generated references.")
    ap.add_argument("--no-gen", action="store_true", help="skip gen_cli_ref.py and gen_controls_ref.py --check")
    ap.add_argument("--strict", action="store_true", help="a missing PENDING file, a coverage gap or a plain-language "
                    "error is a problem, not a warning")
    ap.add_argument("--verbose", action="store_true", help="list every long sentence and long paragraph")
    ap.add_argument("--list", action="store_true", help="print the pages that are checked and exit")
    args = ap.parse_args()
    checked = pages()
    if args.list:
        print("\n".join(checked))
        return 0
    problems, warnings = [], []
    for rel in REQUIRED:
        if not os.path.isfile(os.path.join(ROOT, rel)):
            problems.append(f"{rel}: required page missing")
    texts, plain_errors, plain_warnings = [], [], []
    for rel in checked:
        text = read(rel)
        texts.append(text)
        check_links(rel, text, problems, warnings, args.strict)
        check_howto(rel, text, problems)
        e, w = check_plain(rel, text)
        plain_errors += e
        plain_warnings += w
    gaps = [f"coverage: the {kind} {name} is not named in README.md or docs/"
            for kind, name in check_coverage("\n".join(texts), product_names())]
    report_gaps(gaps + plain_errors, problems, warnings, args.strict)
    if args.verbose:
        warnings += plain_warnings
    elif plain_warnings:
        print(f"plain language: {len(plain_warnings)} warning(s) (long sentences or paragraphs; --verbose lists them)")
    if not args.no_gen:
        run_generator("gen_cli_ref.py", problems)
        run_generator("gen_controls_ref.py", problems)
    run_ui_text(problems)
    for w in warnings:
        print("warning: " + w)
    for p in problems:
        print(p)
    print(f"check_docs: {len(checked)} pages, {len(problems)} problem(s), {len(warnings)} warning(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
