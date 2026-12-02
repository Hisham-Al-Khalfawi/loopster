#!/usr/bin/env python3
"""Render terminal output with ANSI colours as an HTML <pre> page (PUBLISH § 4 terminal images).

Usage: ansi2html.py [--theme dark|campbell] [--title TEXT] [--replace OLD=NEW ...] < output.ans > page.html
Handles SGR codes 0, 1, 2, 22, 30-37, 39, 90-97 and 38;5;n (256 colours); other escapes are dropped.
--replace rewrites text before rendering (e.g. a temp directory to the demo's display root /home/demo).
"""
import argparse
import html
import re
import sys

THEMES = {
    # name: (background, foreground, 16 base colours)
    "dark": ("#1e1e1e", "#d4d4d4", ["#000000", "#cd3131", "#0dbc79", "#e5e510", "#2472c8", "#bc3fbc", "#11a8cd", "#e5e5e5",
                                     "#666666", "#f14c4c", "#23d18b", "#f5f543", "#3b8eea", "#d670d6", "#29b8db", "#ffffff"]),
    "campbell": ("#0c0c0c", "#cccccc", ["#0c0c0c", "#c50f1f", "#13a10e", "#c19c00", "#0037da", "#881798", "#3a96dd", "#cccccc",
                                        "#767676", "#e74856", "#16c60c", "#f9f1a5", "#3b78ff", "#b4009e", "#61d6d6", "#f2f2f2"]),
}


def xterm256(n, base):
    if n < 16:
        return base[n]
    if n < 232:
        n -= 16
        steps = [0, 95, 135, 175, 215, 255]
        return "#%02x%02x%02x" % (steps[n // 36], steps[(n // 6) % 6], steps[n % 6])
    v = 8 + (n - 232) * 10
    return "#%02x%02x%02x" % (v, v, v)


def render(text, theme="dark", title=""):
    bg, fg, base = THEMES[theme]
    text = text.replace("\r\n", "\n").replace("\r", "")
    text = re.sub(r"\x1b\][^\x07]*\x07", "", text)          # OSC
    out, color, bold, dim = [], None, False, False
    pos = 0
    for m in re.finditer(r"\x1b\[([0-9;?]*)([A-Za-z])", text):
        out.append(span(text[pos:m.start()], color, bold, dim))
        pos = m.end()
        if m.group(2) != "m":
            continue
        codes = [int(c) if c.isdigit() else 0 for c in (m.group(1) or "0").split(";")]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                color, bold, dim = None, False, False
            elif c == 1:
                bold = True
            elif c == 2:
                dim = True
            elif c == 22:
                bold = dim = False
            elif 30 <= c <= 37:
                color = base[c - 30]
            elif 90 <= c <= 97:
                color = base[c - 90 + 8]
            elif c == 39:
                color = None
            elif c == 38 and i + 2 < len(codes) and codes[i + 1] == 5:
                color = xterm256(codes[i + 2], base)
                i += 2
            i += 1
    out.append(span(text[pos:], color, bold, dim))
    body = "".join(out).rstrip("\n")
    cap = '<div class="cap">%s</div>' % html.escape(title) if title else ""
    return ("<!doctype html><meta charset=utf-8><style>"
            "html,body{margin:0;background:%s}"
            "pre{margin:0;padding:16px 20px;width:960px;box-sizing:content-box;color:%s;"
            "font:14px/1.35 'DejaVu Sans Mono','Cascadia Mono',Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere}"
            ".cap{font:12px sans-serif;color:#888;padding:8px 20px 0}</style>"
            "%s<pre id=term>%s</pre>" % (bg, fg, cap, body))


def span(s, color, bold, dim):
    if not s:
        return ""
    s = html.escape(s)
    st = []
    if color:
        st.append("color:" + color)
    if bold:
        st.append("font-weight:bold")
    if dim:
        st.append("opacity:.62")
    return '<span style="%s">%s</span>' % (";".join(st), s) if st else s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme", default="dark", choices=sorted(THEMES))
    ap.add_argument("--title", default="")
    ap.add_argument("--replace", action="append", default=[])
    a = ap.parse_args()
    text = sys.stdin.buffer.read().decode("utf-8", "replace")
    for r in a.replace:
        old, _, new = r.partition("=")
        if old:
            text = text.replace(old, new)
    sys.stdout.write(render(text, a.theme, a.title))


if __name__ == "__main__":
    main()
