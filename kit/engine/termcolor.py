"""Coloured step lines in the terminal (OWNER-UX § 6l Terminal, 4.9 S001).

The whole line of a step takes its state colour (foreground) and always keeps its text mark: `[done]`, `[run]`,
`[retry]`, `[halt]`, `[todo]`. Parent lines take the roll-up (`stepstate.rollup`). States are the keys of
`engine/stepstate.py`.

- Depth: 24-bit when the terminal says so (`COLORTERM=truecolor|24bit`, Windows Terminal, iTerm, WezTerm,
  VS Code), else 256 colours (`TERM=*256color*`), else the 16 basic colours (green, cyan, yellow, magenta).
- Control: `--color auto|always|never` (auto = colour only on a terminal), `NO_COLOR` turns colour off and
  `FORCE_COLOR` on (`1` = 16, `2` = 256, `3` = 24-bit, `0`/`false` = off) in auto mode; the flag wins over both.
- Colours: `LOOPSTER_STATUS_COLORS=done:#2da44e,run:#008080,retry:#e3b300,halt:#C13067` (machine config or
  environment; a bad entry falls back to its default). `--theme light` darkens yellow and green for white
  backgrounds (only where the owner kept the defaults).
- Blinking: none here. `dashboard.py` passes `dim=True` every other second for `run`/`retry` lines (SGR 2, no
  SGR 5 blink); one-shot outputs are steady.
- Windows: colour needs VT processing, switched on by `os_compat.enable_vt` (else no colour).
"""

import os
import re
import sys

KEYS = ("done", "run", "retry", "halt", "todo")
MARKS = {k: "[%s]" % k for k in KEYS}
DEFAULTS = {"done": "#2da44e", "run": "#008080", "retry": "#e3b300", "halt": "#C13067"}
LIGHT = {"done": "#1a7f37", "retry": "#9a6700"}          # darker green and yellow for white backgrounds
MUTED = {"dark": "#8b949e", "light": "#6e7781"}          # not started: the muted text colour
BASIC = {"done": 32, "run": 36, "retry": 33, "halt": 35, "todo": 90}
BLINKING = ("run", "retry")
MODES = ("auto", "always", "never")
THEMES = ("auto", "dark", "light")
RANK = {0: 0, 16: 1, 256: 2, 24: 3}   # depths in order: 24 (24-bit) is the richest, not a number to compare
SETTING = "LOOPSTER_STATUS_COLORS"
HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def mark(key):
    return MARKS.get(key, MARKS["todo"])


def parse_colors(spec):
    """{state: '#rrggbb'} of the valid entries of SPEC (`done:#2da44e,run:#008080,…`); bad ones are left out."""
    out = {}
    for part in (spec or "").split(","):
        k, _, v = part.partition(":")
        k, m = k.strip().lower(), HEX_RE.match(v.strip())
        if k in DEFAULTS and m:
            out[k] = "#" + m.group(1).lower()
    return out


def setting(env=None):
    """The LOOPSTER_STATUS_COLORS value: the environment, else the machine config (config.py), else ""."""
    env = os.environ if env is None else env
    if env.get(SETTING):
        return env[SETTING]
    try:
        import config
        return config.get(SETTING, "", warn=False) or ""
    except Exception:  # noqa: BLE001  (no config.py beside this kit: defaults)
        return ""


def _force(v):
    v = (v or "").strip().lower()
    if v in ("0", "false", "no", "off"):
        return 0
    return {"2": 256, "3": 24}.get(v, 16)


def _rich(env):
    if (env.get("COLORTERM") or "").lower() in ("truecolor", "24bit") or env.get("WT_SESSION"):
        return 24
    if env.get("TERM_PROGRAM") in ("iTerm.app", "WezTerm", "vscode"):
        return 24
    return 256 if "256" in (env.get("TERM") or "") else 16


def depth(stream=None, mode="auto", env=None, enable_vt=None):
    """0 (no colour), 16, 256 or 24 (24-bit) for STREAM under MODE and ENV.

    enable_vt: callable(stream) -> bool that switches VT processing on (Windows); None = os_compat.enable_vt."""
    env = os.environ if env is None else env
    stream = sys.stdout if stream is None else stream
    mode = mode if mode in MODES else "auto"
    if mode == "never":
        return 0
    forced = 0
    if mode == "auto":
        if env.get("NO_COLOR"):
            return 0
        if env.get("FORCE_COLOR") is not None and env.get("FORCE_COLOR") != "":
            forced = _force(env["FORCE_COLOR"])
            if not forced:
                return 0
    if mode == "auto" and not forced:
        try:
            tty = stream.isatty()
        except (AttributeError, ValueError):
            tty = False
        if not tty or env.get("TERM") == "dumb":
            return 0
    if enable_vt is None:
        try:
            import os_compat
            enable_vt = os_compat.enable_vt
        except ImportError:  # pragma: no cover
            enable_vt = None
    if enable_vt is not None and not enable_vt(stream) and mode == "auto" and not forced:
        return 0
    rich = _rich(env)
    return max(forced, rich, key=RANK.get) if forced else rich


def _rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def nearest256(h):
    """The xterm-256 index nearest to '#rrggbb' (the 6x6x6 cube or the grey ramp)."""
    r, g, b = _rgb(h)
    steps = (0, 95, 135, 175, 215, 255)

    def near(v):
        return min(range(6), key=lambda i: abs(steps[i] - v))
    ci = (near(r), near(g), near(b))
    cube = (steps[ci[0]], steps[ci[1]], steps[ci[2]])
    grey_i = min(23, max(0, round((sum((r, g, b)) / 3 - 8) / 10)))
    grey = 8 + grey_i * 10

    def dist(c):
        return sum((a - b) ** 2 for a, b in zip(c, (r, g, b)))
    if dist((grey, grey, grey)) < dist(cube):
        return 232 + grey_i
    return 16 + 36 * ci[0] + 6 * ci[1] + ci[2]


class Painter:
    """Paints whole step lines: `Painter(depth, theme, spec).line(text, key, dim=False)`."""

    def __init__(self, level=0, theme="dark", spec=""):
        self.level = level
        self.theme = "light" if theme == "light" else "dark"
        own = parse_colors(spec)
        cols = dict(DEFAULTS)
        if self.theme == "light":
            cols.update(LIGHT)
        cols.update(own)
        cols["todo"] = MUTED[self.theme]
        self.colors = cols
        self.custom = set(own)

    @property
    def on(self):
        return self.level > 0

    def sgr(self, key):
        key = key if key in KEYS else "todo"
        if self.level == 24:
            return "38;2;%d;%d;%d" % _rgb(self.colors[key])
        if self.level == 256:
            return "38;5;%d" % nearest256(self.colors[key])
        return str(BASIC[key])

    def line(self, text, key, dim=False):
        """TEXT in KEY's colour (dimmed when DIM); TEXT unchanged without colour. The mark is the caller's."""
        if not self.on:
            return text
        return "\x1b[%s%sm%s\x1b[0m" % ("2;" if dim else "", self.sgr(key), text)

    def badge(self, text, badge, key=None, dim=False):
        """TEXT (a step line, painted whole in KEY's colour or plain) with its provider BADGE (`badge_text`)
        coloured as FEATURES § 23.3 says: the provider id in its slot colour, then KEY's colour again (the
        default colour when KEY is None), so the brackets and `+n` keep the line's colour. TEXT unchanged
        without colour or badge."""
        if not self.on or not badge or badge not in text:
            return text
        pid = badge[2:-1].split(" ")[0]
        slot = provider_slot(pid)
        code = str(PROV_16[slot]) if self.level == 16 else \
            "38;5;%d" % PROV_256[slot][1 if self.theme == "light" else 0]
        back = "\x1b[%s%sm" % ("2;" if dim else "", self.sgr(key)) if key else ""
        return text.replace(badge, " [\x1b[%sm%s\x1b[0m%s%s" % (code, pid, back, badge[2 + len(pid):]), 1)


# FEATURES § 23.3: provider badge colours per palette slot: 256-colour code (dark · light theme) and, on a
# 16-colour terminal, the nearest basic colour.
PROV_256 = {0: (32, 25), 1: (74, 31), 2: (36, 29), 3: (185, 100), 4: (214, 136), 5: (166, 166), 6: (175, 132),
            7: (245, 243)}
PROV_16 = {0: 34, 1: 36, 2: 32, 3: 33, 4: 33, 5: 31, 6: 35, 7: 90}


def provider_slot(pid):
    """attempts.provider_slot (the one rule, FEATURES § 23.3); the same FNV-1a rule when engine/attempts.py is
    not importable."""
    try:
        import attempts  # noqa: E402  (engine/ beside this file)
        return attempts.provider_slot(pid)
    except (ImportError, AttributeError):  # pragma: no cover
        h = 0x811C9DC5
        for b in str(pid).encode("utf-8"):
            h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
        return h % 8


def badge_text(step, show):
    """' [openai]' or ' [openai +1]' to follow a step id (FEATURES § 23.5): the finishing (or last) attempt's
    provider and the number of other providers among its attempts; '' when SHOW is false or the step has no
    attempt, so lines without badges stay the 4.9 lines byte for byte."""
    pid = (step or {}).get("provider") if show else None
    if not pid:
        return ""
    n = len({p.get("provider") for p in step.get("providers") or []} - {pid, None})
    return " [%s%s]" % (pid, " +%d" % n if n else "")


def painter(stream=None, mode="auto", theme="auto", env=None, enable_vt=None):
    """The Painter for STREAM under the --color MODE, --theme THEME and the LOOPSTER_STATUS_COLORS setting."""
    return Painter(depth(stream, mode, env, enable_vt), theme, setting(env))


def blink_dim(key, now):
    """True on the dimmed half of the 1 s alternation of running and retry lines (dashboard only)."""
    return key in BLINKING and int(now) % 2 == 1


def remaining_key(s):
    """The state key of a remaining-list step of status.py (labels from engine/problems.py)."""
    labels = s.get("labels") or []
    if any(not str(x).startswith("held") for x in labels):   # `held up by …` / `held` (a gate): not started
        return "halt"
    return "todo"


def gate_key(g):
    """The state key of a stage gate of `gates.summary`: done once applied or ticked, halt while the loop waits at
    it (open), else todo (upcoming, pending)."""
    st = g.get("status")
    if g.get("mark") == "x" or st == "done" or (st in ("answered", "defaulted") and g.get("applied")):
        return "done"
    if st in ("open", "answered", "defaulted"):
        return "halt"
    return "todo"


def running_key(attempt):
    try:
        return "retry" if int(attempt or 1) >= 2 else "run"
    except (TypeError, ValueError):
        return "run"
