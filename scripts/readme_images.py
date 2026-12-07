"""Generate the SVG images used in README.md.

Terminal output and matrix cells come from running toolglot itself, so the images
stay truthful. Re-run after changing rules or output formats:

    python scripts/readme_images.py
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path
from typing import List, Tuple
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

import toolglot  # noqa: E402
from tests import fixtures as fx  # noqa: E402

OUT = ROOT / "docs" / "images"

MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace"
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

# palette
BG = "#0d1117"
PANEL = "#161b22"
BORDER = "#30363d"
FG = "#e6edf3"
MUTED = "#8b949e"
ACCENT = "#a78bfa"  # violet
BLUE = "#58a6ff"
GREEN = "#3fb950"
AMBER = "#d29922"
RED = "#f85149"
ACTION_COLORS = {"rewritten": BLUE, "relocated": AMBER, "added": GREEN, "removed": MUTED, "withheld": RED}


def t(x: float, y: float, s: str, *, size: int = 14, fill: str = FG, family: str = MONO, weight: str = "normal",
      anchor: str = "start", extra: str = "") -> str:
    return (f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" fill="{fill}" '
            f'font-weight="{weight}" text-anchor="{anchor}" {extra}>{escape(s)}</text>')


def svg(w: int, h: int, body: List[str], title: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-label="{escape(title)}">\n<title>{escape(title)}</title>\n'
            + "\n".join(body) + "\n</svg>\n")


# ---------------------------------------------------------------- hero

def hero() -> str:
    w, h = 1280, 380
    b = [
        '<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#0d1117"/><stop offset="1" stop-color="#1c1535"/></linearGradient>'
        '<linearGradient id="word" x1="0" y1="0" x2="1" y2="0">'
        f'<stop offset="0" stop-color="{ACCENT}"/><stop offset="1" stop-color="{BLUE}"/></linearGradient></defs>',
        f'<rect width="{w}" height="{h}" rx="18" fill="url(#bg)"/>',
        t(72, 150, "toolglot", size=76, family=SANS, weight="800", fill="url(#word)"),
        t(76, 200, "One tool schema, every model.", size=28, family=SANS, weight="600"),
        t(76, 246, "Rewrites LLM tool schemas so each provider accepts them,", size=17, family=SANS, fill=MUTED),
        t(76, 272, "reports every change, and checks the model's arguments", size=17, family=SANS, fill=MUTED),
        t(76, 298, "against your original schema.", size=17, family=SANS, fill=MUTED),
        t(76, 340, "zero dependencies  ·  no network calls  ·  Python 3.9+", size=14, fill=ACCENT),
    ]
    # source schema box
    sx, sy, sw, sh = 660, 140, 190, 96
    b.append(f'<rect x="{sx}" y="{sy}" width="{sw}" height="{sh}" rx="12" fill="{PANEL}" stroke="{ACCENT}" '
             'stroke-width="2"/>')
    b.append(t(sx + sw / 2, sy + 30, "{ }", size=22, fill=ACCENT, anchor="middle", weight="bold"))
    b.append(t(sx + sw / 2, sy + 58, "your tool schema", size=14, family=SANS, anchor="middle"))
    b.append(t(sx + sw / 2, sy + 80, "OpenAI · MCP · Pydantic …", size=11, family=SANS, fill=MUTED, anchor="middle"))
    providers = ["OpenAI", "Claude", "Gemini", "DeepSeek", "Kimi", "llama.cpp"]
    px, pw, ph, gap = 980, 210, 40, 12
    top = (h - (len(providers) * ph + (len(providers) - 1) * gap)) / 2
    for i, name in enumerate(providers):
        y = top + i * (ph + gap)
        cy = y + ph / 2
        b.append(f'<path d="M{sx + sw} {sy + sh / 2} C {sx + sw + 70} {sy + sh / 2}, {px - 70} {cy}, {px} {cy}" '
                 f'fill="none" stroke="{ACCENT}" stroke-opacity="0.55" stroke-width="2"/>')
        b.append(f'<rect x="{px}" y="{y}" width="{pw}" height="{ph}" rx="20" fill="{PANEL}" stroke="{BORDER}"/>')
        b.append(f'<circle cx="{px + 22}" cy="{cy}" r="9" fill="{GREEN}"/>')
        b.append(f'<path d="M{px + 17.5} {cy} l3 3 l6 -6" fill="none" stroke="{BG}" stroke-width="2.2" '
                 'stroke-linecap="round" stroke-linejoin="round"/>')
        b.append(t(px + 42, cy + 5, name, size=15, family=SANS, weight="600"))
    b.append(t(sx + sw / 2, sy + sh + 32, "toolglot.fix()", size=14, fill=ACCENT, anchor="middle"))
    return svg(w, h, b, "toolglot: one tool schema, every model")


# ---------------------------------------------------------------- how it works

def _box(x: float, y: float, w: float, h: float, title: str, sub: str, *, stroke: str = BORDER, code: bool = False,
         sub2: str = "") -> List[str]:
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{PANEL}" stroke="{stroke}" '
           'stroke-width="1.5"/>']
    out.append(t(x + w / 2, y + (h / 2 - 4 if sub else h / 2 + 5), title, size=15 if code else 16,
                 family=MONO if code else SANS, weight="600", anchor="middle", fill=ACCENT if code else FG))
    if sub:
        out.append(t(x + w / 2, y + h / 2 + 18, sub, size=12, family=SANS, fill=MUTED, anchor="middle"))
    if sub2:
        out.append(t(x + w / 2, y + h / 2 + 35, sub2, size=12, family=SANS, fill=MUTED, anchor="middle"))
    return out


def _arrow(x1: float, y1: float, x2: float, y2: float, color: str = MUTED) -> str:
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="2" marker-end="url(#ah)"/>'


def how_it_works() -> str:
    w, h = 1280, 470
    b = [
        f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
        f'orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{MUTED}"/></marker></defs>',
        f'<rect width="{w}" height="{h}" rx="18" fill="{BG}"/>',
        t(40, 50, "REQUEST", size=13, family=SANS, weight="700", fill=ACCENT, extra='letter-spacing="2"'),
        t(40, 330, "RESPONSE", size=13, family=SANS, weight="700", fill=ACCENT, extra='letter-spacing="2"'),
    ]
    bw, bh, y1 = 250, 92, 78
    xs = [40, 360, 680, 1000]
    b += _box(xs[0], y1, bw, bh, "Your tools", "OpenAI · Anthropic · Gemini", sub2="MCP · Pydantic · LangChain")
    b += _box(xs[1], y1, bw, bh, "toolglot.fix()", "rewrite → lint own output", stroke=ACCENT, code=True,
              sub2="model= picks the rule set")
    b += _box(xs[2], y1, bw, bh, "Provider-ready tools", "same shape you passed in", sub2="unfixable tools withheld")
    b += _box(xs[3], y1, bw - 10, bh, "LLM API", "no 400 for the whole request", stroke=GREEN)
    for i in range(3):
        b.append(_arrow(xs[i] + bw, y1 + bh / 2, xs[i + 1] - 4, y1 + bh / 2))
    # report card under fix()
    rx, ry, rw, rh = xs[1], 205, bw, 92
    b.append(_arrow(rx + rw / 2, y1 + bh, rx + rw / 2, ry - 4))
    b.append(f'<rect x="{rx}" y="{ry}" width="{rw}" height="{rh}" rx="12" fill="{PANEL}" stroke="{BORDER}" '
             'stroke-dasharray="5 4"/>')
    b.append(t(rx + 16, ry + 26, "report", size=14, weight="600", fill=ACCENT))
    acts = list(ACTION_COLORS.items())
    for i, (name, color) in enumerate(acts):
        cx = rx + 16 + (i % 3) * 80
        cy = ry + 52 + (i // 3) * 24
        b.append(f'<circle cx="{cx + 4}" cy="{cy - 4}" r="4" fill="{color}"/>')
        b.append(t(cx + 13, cy, name, size=11, fill=FG))
    # response lane
    y2 = 360
    b += _box(xs[3], y2, bw - 10, bh, "tool_call.arguments", "what the model sent back", code=True)
    b += _box(xs[2], y2, bw, bh, "report.validate()", "checks the ORIGINAL schema", stroke=ACCENT, code=True,
              sub2="drops strict-mode nulls")
    b += _box(xs[1], y2, bw, bh, "Clean arguments", "every relocated rule enforced", stroke=GREEN)
    b += _box(xs[0], y2, bw, bh, "ArgumentsError", '"precision: must be <= 10"', stroke=RED,
              sub2="send it back to the model")
    b.append(_arrow(xs[3] + bw / 2 - 5, y1 + bh, xs[3] + bw / 2 - 5, y2 - 4))
    b.append(_arrow(xs[3], y2 + bh / 2, xs[2] + bw + 4, y2 + bh / 2))
    b.append(_arrow(xs[2], y2 + bh / 2, xs[1] + bw + 4, y2 + bh / 2))
    b.append(f'<path d="M{xs[2] + bw / 2} {y2} C {xs[2] + bw / 2} {y2 - 40}, {xs[0] + bw / 2} {y2 - 40}, '
             f'{xs[0] + bw / 2} {y2 - 4}" fill="none" stroke="{RED}" stroke-opacity="0.7" stroke-width="2" '
             'stroke-dasharray="5 4" marker-end="url(#ah)"/>')
    b.append(t(xs[1] + bw / 2, y2 - 34, "invalid", size=12, family=SANS, fill=RED, anchor="middle"))
    return svg(w, h, b, "How toolglot works: fix() before the request, validate() after the response")


# ---------------------------------------------------------------- terminal

def _report_session() -> List[Tuple[str, str]]:
    """(kind, text) lines: kind is 'in' (prompt), 'out' or 'err'."""
    tools = [{"type": "function", "function": {"name": "spawn_agent", "parameters": fx.MASTRA_AGENT}}]
    fixed, report = toolglot.fix(tools, model="google/gemini-3-flash")
    lines: List[Tuple[str, str]] = [
        ("in", 'tools, report = toolglot.fix(tools, model="google/gemini-3-flash")'),
        ("in", "print(report)"),
    ]
    lines += [("out", ln) for ln in str(report).splitlines()]
    args = {"prompt": "summarise the repo", "suspendedToolRunId": "", "maxSteps": 1}
    lines.append(("in", f"report.validate(\"spawn_agent\", {args!r})".replace("'", '"')))
    try:
        report.validate("spawn_agent", args)
        raise SystemExit("expected an ArgumentsError for the README image")
    except toolglot.ArgumentsError as e:
        lines.append(("err", f"toolglot.ArgumentsError: {e}"))
    return lines


def terminal(lines: List[Tuple[str, str]], title: str) -> str:
    cw, lh, pad, top = 8.43, 22, 24, 52
    maxlen = max(len(s) + (4 if k == "in" else 0) for k, s in lines)
    w = int(max(860, pad * 2 + maxlen * cw))
    h = top + pad + len(lines) * lh + 8
    b = [
        f'<rect width="{w}" height="{h}" rx="12" fill="{BG}" stroke="{BORDER}"/>',
        f'<path d="M0 12 a12 12 0 0 1 12 -12 h{w - 24} a12 12 0 0 1 12 12 v24 h-{w} z" fill="{PANEL}"/>',
        f'<line x1="0" y1="36" x2="{w}" y2="36" stroke="{BORDER}"/>',
    ]
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        b.append(f'<circle cx="{20 + i * 20}" cy="18" r="6" fill="{c}"/>')
    b.append(t(w / 2, 23, title, size=12, family=SANS, fill=MUTED, anchor="middle"))
    y = top + pad - 6
    for kind, s in lines:
        if kind == "in":
            b.append(f'<text x="{pad}" y="{y}" font-family="{MONO}" font-size="14" xml:space="preserve">'
                     f'<tspan fill="{GREEN}">&gt;&gt;&gt; </tspan><tspan fill="{FG}">{escape(s)}</tspan></text>')
        elif kind == "err":
            b.append(t(pad, y, s, fill=RED, extra='xml:space="preserve"'))
        else:
            spans = _color_report_line(s)
            b.append(f'<text x="{pad}" y="{y}" font-family="{MONO}" font-size="14" xml:space="preserve">'
                     f"{spans}</text>")
        y += lh
    return svg(w, h, b, title)


def _color_report_line(s: str) -> str:
    if s.startswith("toolglot["):
        return f'<tspan fill="{ACCENT}" font-weight="bold">{escape(s)}</tspan>'
    for action, color in ACTION_COLORS.items():
        token = f" {action} "
        i = s.find(token)
        if i > 0:
            head, tail = s[:i + 1], s[i + 1 + len(action):]
            # split "  tool.path   keyword" so the location stands out
            return (f'<tspan fill="{FG}">{escape(head)}</tspan>'
                    f'<tspan fill="{color}" font-weight="bold">{escape(action)}</tspan>'
                    f'<tspan fill="{MUTED}">{escape(tail)}</tspan>')
    return f'<tspan fill="{FG}">{escape(s)}</tspan>'


# ---------------------------------------------------------------- matrix

ROWS = [
    ("pydantic_calc", "Pydantic Optional[int] with ge/le", "pydantic"),
    ("notion", "Notion MCP: top-level anyOf", "langchain#39271"),
    ("apollo", "Apollo MCP: required-only anyOf", "openclaw#113130"),
    ("mastra", "Mastra: type arrays, z.any()", "mastra#13988"),
    ("browse", "browse MCP: untyped enums", "opencode#63762"),
    ("codex", "Codex: Literal(true)", "openclaw#113130"),
    ("set_size", "draft-07 tuple items", "hermes-agent#146695"),
    ("dispatch", "Record → patternProperties", "openclaw#212313"),
    ("cron", "OpenClaw cron: \\S, huge maxLength", "openclaw#107449"),
    ("uw", "Unusual Whales: string|integer", "openclaw#83361"),
    ("flux", "flux-operator: no parameters", "openclaw#60158"),
    ("tree", "Recursive $ref tree", "self-referencing $defs"),
]
COLS = ["openai-strict", "anthropic", "anthropic-strict", "gemini", "gemini-openapi", "deepseek", "kimi", "llamacpp"]
CELL = {"ok": ("as-is", "#21262d", MUTED, BORDER),
        "fixed": ("fixed", "#0f2d1c", GREEN, GREEN),
        "withheld": ("withheld", "#2d2210", AMBER, AMBER)}


def verdict(schema, target: str) -> str:
    if not toolglot.lint(schema, toolglot.rules.get(target)):
        return "ok"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            toolglot.fix(schema, target=target)
            return "fixed"
        except toolglot.UnfixableSchema:
            return "withheld"


def matrix() -> str:
    lw, cw, rh, top, pad = 330, 112, 38, 128, 28
    w = pad * 2 + lw + cw * len(COLS)
    h = top + rh * len(ROWS) + 76
    b = [f'<rect width="{w}" height="{h}" rx="14" fill="{BG}" stroke="{BORDER}"/>',
         t(pad, 44, "Real schemas from public 400 reports", size=20, family=SANS, weight="700"),
         t(pad, 70, "What each rule set says about the raw schema, and what toolglot.fix() does with it",
           size=13, family=SANS, fill=MUTED)]
    for j, col in enumerate(COLS):
        cx = pad + lw + j * cw + cw / 2
        b.append(t(cx, top - 16, col, size=12, anchor="middle", fill=FG, weight="600"))
    counts = {"ok": 0, "fixed": 0, "withheld": 0}
    for i, (key, label, src) in enumerate(ROWS):
        y = top + i * rh
        if i % 2 == 0:
            b.append(f'<rect x="{pad - 10}" y="{y}" width="{w - 2 * pad + 20}" height="{rh}" rx="6" fill="{PANEL}"/>')
        b.append(t(pad, y + 17, label, size=13, family=SANS, fill=FG))
        b.append(t(pad, y + 31, src, size=10, fill=MUTED))
        for j, col in enumerate(COLS):
            v = verdict(fx.ALL[key], col)
            counts[v] += 1
            text, fill, fg, stroke = CELL[v]
            cx = pad + lw + j * cw + 8
            b.append(f'<rect x="{cx}" y="{y + 7}" width="{cw - 16}" height="{rh - 14}" rx="12" fill="{fill}" '
                     f'stroke="{stroke}"/>')
            b.append(t(cx + (cw - 16) / 2, y + rh / 2 + 4.5, text, size=12, family=SANS, fill=fg, anchor="middle",
                       weight="600" if v != "ok" else "normal"))
    ly = h - 30
    legend = [("as-is", "accepted unchanged"), ("fixed", "rewritten, passes the linter"),
              ("withheld", "can't be expressed: dropped with a warning, other tools still sent")]
    x = pad
    for (name, desc), v in zip(legend, ("ok", "fixed", "withheld")):
        _, fill, fg, stroke = CELL[v]
        b.append(f'<rect x="{x}" y="{ly - 14}" width="62" height="20" rx="10" fill="{fill}" stroke="{stroke}"/>')
        b.append(t(x + 31, ly + 1, name, size=11, family=SANS, fill=fg, anchor="middle"))
        b.append(t(x + 70, ly + 1, desc, size=12, family=SANS, fill=MUTED))
        x += 70 + len(desc) * 6.6 + 30
    print(f"matrix: {counts}")
    return svg(w, h, b, "Compatibility matrix of real-world tool schemas per provider rule set")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    files = {
        "hero.svg": hero(),
        "how-it-works.svg": how_it_works(),
        "report.svg": terminal(_report_session(), "python — toolglot"),
        "matrix.svg": matrix(),
    }
    for name, content in files.items():
        (OUT / name).write_text(content, encoding="utf-8")
        print(f"wrote {OUT.relative_to(ROOT) / name}")


if __name__ == "__main__":
    main()
