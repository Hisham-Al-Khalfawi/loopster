#!/usr/bin/env python3
"""Check the user documentation: README.md and the public pages under docs/.

  python3 tools/check_docs.py            run every check; print each problem; exit 1 when there is one
  python3 tools/check_docs.py --no-gen   skip the generated-reference checks (gen_cli_ref, gen_controls_ref)
  python3 tools/check_docs.py --strict   also fail on a missing PENDING file (CONTRIBUTING.md …)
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


def main():
    ap = argparse.ArgumentParser(description="Check README.md and docs/*.md: links, anchors, images, "
                                 "required pages, both OS forms, generated references.")
    ap.add_argument("--no-gen", action="store_true", help="skip gen_cli_ref.py and gen_controls_ref.py --check")
    ap.add_argument("--strict", action="store_true", help="a missing PENDING file is a problem, not a warning")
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
    for rel in checked:
        text = read(rel)
        check_links(rel, text, problems, warnings, args.strict)
        check_howto(rel, text, problems)
    if not args.no_gen:
        run_generator("gen_cli_ref.py", problems)
        run_generator("gen_controls_ref.py", problems)
    for w in warnings:
        print("warning: " + w)
    for p in problems:
        print(p)
    print(f"check_docs: {len(checked)} pages, {len(problems)} problem(s), {len(warnings)} warning(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
