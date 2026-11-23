#!/usr/bin/env python3
"""Architecture figures of the pdfa11y processing pipeline.

Writes one figure per processing stage (plus overview, routing and GenAI integration) as
SVG, PDF and PNG into the folders ``svg/``, ``pdf/`` and ``png/`` of "Architektur Grafiken".

Content sources (no other source is used):
  docs/processing-pipeline.md, docs/architecture.md, docs/evaluation.md, docs/implementation.md
  and, where these leave details open, the code cited in ../README.md.

Usage:
  python3 build_figures.py              # SVG + PDF + PNG (PDF/PNG need Google Chrome)
  python3 build_figures.py --svg-only
  python3 build_figures.py 01 05        # only figures whose name starts with these prefixes

Only the Python standard library is used.
"""

from __future__ import annotations

import html
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

FONT = "'Helvetica Neue', Helvetica, Arial, sans-serif"
MONO = "Menlo, 'DejaVu Sans Mono', Consolas, monospace"

INK = "#1C2530"
MUTED = "#56616D"
RULE = "#C9D1DA"
RULE2 = "#B4BEC9"
PANEL = "#F3F5F8"
ARROW = "#4F5A66"
RESULT_FILL = "#EDF2F7"

# operation classes (docs/processing-pipeline.md, section 0)
CLS = {
    "D": ("#2B5D9B", "#E8EFF8", "Deterministic"),
    "H": ("#B06500", "#FBF0DF", "Heuristic"),
    "L": ("#18795C", "#E1F2EA", "Learned model"),
    "G": ("#7A3B98", "#F1E8F6", "GenAI"),
}

W_BODY = 14.5   # body text size
W_TITLE = 16    # card title size


# --------------------------------------------------------------------------------------
# text measurement and rich text (**bold**, `mono`)
# --------------------------------------------------------------------------------------

def _cw(ch: str) -> float:
    if ch in "il.,:;'|!’‘":
        return 0.24
    if ch in "jtfrI()[]{}-/ ":
        return 0.31
    if ch in "mwMW":
        return 0.80
    if ch in "≥≤→←↔×·•–—≈∧∨↓↑…":
        return 0.62
    if ch.isupper():
        return 0.66
    if ch.isdigit():
        return 0.556
    return 0.545


def tw(text: str, size: float, style: str = "n") -> float:
    if style == "m":
        return len(text) * 0.64 * size * 0.9
    w = sum(_cw(c) for c in text) * size
    return w * 1.06 if style == "b" else w


_SEG = re.compile(r"\*\*(.+?)\*\*|`(.+?)`|([^*`]+|\*|`)")


def words(line: str) -> list[list[tuple[str, str]]]:
    ws: list[list[tuple[str, str]]] = [[]]
    for m in _SEG.finditer(line):
        if m.group(1) is not None:
            st, t = "b", m.group(1)
        elif m.group(2) is not None:
            st, t = "m", m.group(2)
        else:
            st, t = "n", m.group(3)
        parts = t.split(" ")
        for i, p in enumerate(parts):
            if i > 0:
                ws.append([])
            if p:
                ws[-1].append((p, st))
    return [w for w in ws if w]


def _wlen(w, size, bold):
    return sum(tw(t, size, st if st != "n" else ("b" if bold else "n")) for t, st in w)


def wrap(line: str, width: float, size: float, bold: bool = False):
    lines, cur, curw = [], [], 0.0
    sp = tw(" ", size)
    for w in words(line):
        ww = _wlen(w, size, bold)
        sp = tw(" ", size, "m") if w[0][1] == "m" else tw(" ", size)
        if cur and curw + sp + ww > width:
            lines.append(cur)
            cur, curw = [w], ww
        else:
            curw += (sp if cur else 0) + ww
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def _tspan(t: str, st: str, size: float) -> str:
    if st == "b":
        return f'<tspan font-weight="700">{esc(t)}</tspan>'
    if st == "m":
        return f'<tspan font-family="{MONO}" font-size="{size * 0.9:.1f}">{esc(t)}</tspan>'
    return f"<tspan>{esc(t)}</tspan>"


def tline(x, y, wl, size, color=INK, bold=False, anchor="start", italic=False) -> str:
    pieces = []
    for i, w in enumerate(wl):
        for j, (t, st) in enumerate(w):
            pieces.append(((" " if i and not j else "") + t, st))
    merged: list[tuple[str, str]] = []
    for t, st in pieces:
        if merged and merged[-1][1] == st:
            merged[-1] = (merged[-1][0] + t, st)
        else:
            merged.append((t, st))
    spans = "".join(_tspan(t, st, size) for t, st in merged)
    a = f'x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}"'
    if bold:
        a += ' font-weight="700"'
    if italic:
        a += ' font-style="italic"'
    if anchor != "start":
        a += f' text-anchor="{anchor}"'
    return f'<text {a} xml:space="preserve" style="white-space:pre">{spans}</text>'


def text(f, x, y, s, size=W_BODY, color=INK, bold=False, anchor="start", italic=False):
    f.add(tline(x, y, words(s), size, color, bold, anchor, italic), y + size * 0.3)


# --------------------------------------------------------------------------------------
# figure container
# --------------------------------------------------------------------------------------

class Fig:
    def __init__(self, name: str, w: int = 1000):
        self.name, self.w = name, w
        self.items: list[str] = []
        self.maxy = 0.0

    def add(self, s: str, bottom: float = 0.0):
        self.items.append(s)
        self.maxy = max(self.maxy, bottom)

    def mark(self) -> int:
        return len(self.items)

    def insert(self, idx: int, s: str):
        self.items.insert(idx, s)

    def render(self) -> tuple[str, int]:
        h = int(math.ceil(self.maxy + 26))
        defs = ('<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" '
                f'markerWidth="11" markerHeight="11" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
                f'fill="{ARROW}"/></marker></defs>')
        body = "\n".join(self.items)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{h}" viewBox="0 0 {self.w} {h}" '
               f'font-family="{FONT}">\n<rect width="{self.w}" height="{h}" fill="#FFFFFF"/>\n{defs}\n{body}\n</svg>\n')
        return svg, h


# --------------------------------------------------------------------------------------
# drawing primitives
# --------------------------------------------------------------------------------------

def para(f, x, y, lines, width, size=W_BODY, color=INK, lh=1.36, bold=False, anchor="start", draw=True,
         italic=False) -> float:
    cy = y
    out = []
    for line in lines:
        if line == "":
            cy += size * 0.45
            continue
        ind, bullet = 0.0, None
        if line[:2] in ("• ", "– ", "✓ ", "✗ "):
            bullet, line = line[0], line[2:]
            ind = size * 0.95
        for k, l in enumerate(wrap(line, width - ind, size, bold)):
            base = cy + size * 0.98
            if bullet and k == 0:
                bc = {"✓": CLS["L"][0], "✗": "#A33A3A"}.get(bullet, MUTED)
                out.append(f'<text x="{x + 1:.1f}" y="{base:.1f}" font-size="{size}" fill="{bc}">{bullet}</text>')
            out.append(tline(x + ind, base, l, size, color, bold, anchor, italic))
            cy += size * lh
    if draw and f is not None:
        f.add("".join(out), cy)
    return cy - y


def badge(f, x, y, c, s=22):
    col = CLS[c][0]
    f.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{s}" height="{s}" rx="5" fill="{col}"/>'
          f'<text x="{x + s / 2:.1f}" y="{y + s / 2 + s * 0.22:.1f}" font-size="{s * 0.62:.1f}" font-weight="700" '
          f'fill="#FFFFFF" text-anchor="middle">{c}</text>', y + s)


def card(f, x, y, w, num, title, cls="", body=(), opt=False, size=W_BODY, tsize=W_TITLE, cond=None,
         fill="#FFFFFF", draw=True, minh=46) -> float:
    pad = 11
    left = 46 if num is not None else 18
    bw = 26 * len(cls)
    twid = w - left - pad - bw - 4
    th = para(None, 0, 0, [title], twid, tsize, bold=True, draw=False)
    ch = size * 0.92 * 1.36 if cond else 0
    body = list(body)
    bh = para(None, 0, 0, body, w - left - pad, size, draw=False) if body else 0
    h = max(minh, pad + th + ch + (3 + bh if body else 0) + pad - 5)
    if not draw:
        return h
    col = CLS[cls[0]][0] if cls else MUTED
    dash = ' stroke-dasharray="6 4"' if opt else ""
    f.add(f'<rect x="{x}" y="{y:.1f}" width="{w}" height="{h:.1f}" rx="7" fill="{fill}" stroke="{RULE2}" '
          f'stroke-width="1.4"{dash}/>', y + h)
    f.add(f'<rect x="{x}" y="{y:.1f}" width="6" height="{h:.1f}" rx="3" fill="{col}"/>')
    if num is not None:
        cx, cy = x + 25, y + pad + tsize * 0.6
        f.add(f'<circle cx="{cx}" cy="{cy:.1f}" r="12.5" fill="{col}"/>'
              f'<text x="{cx}" y="{cy + 4.6:.1f}" font-size="13" font-weight="700" fill="#FFFFFF" '
              f'text-anchor="middle">{esc(str(num))}</text>')
    for i, c in enumerate(cls):
        badge(f, x + w - pad - bw + i * 26 + 4, y + pad - 3, c)
    yy = y + pad
    para(f, x + left, yy, [title], twid, tsize, bold=True)
    yy += th
    if cond:
        f.add(tline(x + left, yy + size * 0.9, words(cond), size * 0.92, MUTED, italic=False))
        yy += ch
    if body:
        para(f, x + left, yy + 3, body, w - left - pad, size)
    return h


def arrow(f, pts, label=None, lpos=None, dashed=False, lsize=12.5, lanchor="start", head=True, color=ARROW):
    d = "M " + " L ".join(f"{px:.1f} {py:.1f}" for px, py in pts)
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    me = ' marker-end="url(#ah)"' if head else ""
    f.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6"{dash}{me}/>', max(p[1] for p in pts))
    if label:
        lx, ly = lpos
        tag(f, lx, ly, label, lsize, lanchor)


def tag(f, x, y, s, size=12.5, anchor="start", color=MUTED, bold=False):
    """Text on a white background (arrow labels)."""
    w = sum(_wlen(wd, size, bold) for wd in words(s)) + tw(" ", size) * (len(words(s)) - 1)
    x0 = x if anchor == "start" else (x - w / 2 if anchor == "middle" else x - w)
    f.add(f'<rect x="{x0 - 3:.1f}" y="{y - size * 0.92:.1f}" width="{w + 6:.1f}" height="{size * 1.3:.1f}" '
          f'fill="#FFFFFF" opacity="0.92"/>')
    f.add(tline(x, y, words(s), size, color, bold, anchor), y + size * 0.4)


def vgap(f, x, y, g=24):
    arrow(f, [(x, y + 1), (x, y + g - 1)])
    return y + g


def diamond(f, cx, cy, w, h, lines, size=14):
    pts = f"{cx},{cy - h / 2} {cx + w / 2},{cy} {cx},{cy + h / 2} {cx - w / 2},{cy}"
    f.add(f'<polygon points="{pts}" fill="{PANEL}" stroke="{INK}" stroke-width="1.5"/>', cy + h / 2)
    n = len(lines)
    lh = size * 1.25
    y0 = cy - (n - 1) * lh / 2 + size * 0.35
    for i, l in enumerate(lines):
        f.add(tline(cx, y0 + i * lh, words(l), size, INK, anchor="middle"))


def doc_icon(f, x, y, w=30, h=38, color=MUTED, fill="#FFFFFF"):
    c = 9
    f.add(f'<path d="M{x} {y} H{x + w - c} L{x + w} {y + c} V{y + h} H{x} Z" fill="{fill}" stroke="{color}" '
          f'stroke-width="1.6"/><path d="M{x + w - c} {y} V{y + c} H{x + w}" fill="none" stroke="{color}" '
          f'stroke-width="1.4"/>' + "".join(
              f'<line x1="{x + 6}" y1="{y + 15 + i * 7}" x2="{x + w - 7 - (i % 2) * 5}" y2="{y + 15 + i * 7}" '
              f'stroke="{color}" stroke-width="1.6"/>' for i in range(3)), y + h)


def iobar(f, x, y, w, kind, title, lines=(), size=W_BODY) -> float:
    result = kind == "RESULT"
    tsz = 11.5
    tagw = tw(kind, tsz, "b") + 16 + len(kind) * 1.2
    tx = x + 62
    title_x = tx + tagw + 10
    th = para(None, 0, 0, [title], x + w - 16 - title_x, 16.5, bold=True, draw=False)
    lines = list(lines)
    bh = para(None, 0, 0, lines, w - (tx - x) - 16, size, draw=False) if lines else 0
    h = max(64, 13 + th + (6 + bh if lines else 0) + 9)
    fill = RESULT_FILL if result else "#FFFFFF"
    stroke = INK if result else MUTED
    sw = 2.2 if result else 1.4
    f.add(f'<rect x="{x}" y="{y:.1f}" width="{w}" height="{h:.1f}" rx="9" fill="{fill}" stroke="{stroke}" '
          f'stroke-width="{sw}"/>', y + h)
    doc_icon(f, x + 17, y + 13, color=stroke)
    f.add(f'<rect x="{tx}" y="{y + 12:.1f}" width="{tagw:.1f}" height="21" rx="4" fill="{stroke}"/>'
          f'<text x="{tx + tagw / 2:.1f}" y="{y + 27:.1f}" font-size="{tsz}" font-weight="700" fill="#FFFFFF" '
          f'text-anchor="middle" letter-spacing="1.2">{kind}</text>')
    para(f, title_x, y + 13, [title], x + w - 16 - title_x, 16.5, bold=True)
    if lines:
        para(f, tx, y + 13 + th + 6, lines, w - (tx - x) - 16, size)
    return h


def panel(f, x, y, w, title, lines, size=13.5, fill=PANEL, stroke=RULE, draw=True, tsize=14.5, dashed=False):
    pad = 12
    th = para(None, 0, 0, [title], w - 2 * pad, tsize, bold=True, draw=False) if title else 0
    bh = para(None, 0, 0, list(lines), w - 2 * pad, size, draw=False) if lines else 0
    h = pad + th + (4 if title and lines else 0) + bh + pad - 4
    if draw:
        dash = ' stroke-dasharray="6 4"' if dashed else ""
        f.add(f'<rect x="{x}" y="{y:.1f}" width="{w}" height="{h:.1f}" rx="8" fill="{fill}" stroke="{stroke}" '
              f'stroke-width="1.3"{dash}/>', y + h)
        yy = y + pad
        if title:
            para(f, x + pad, yy, [title], w - 2 * pad, tsize, bold=True)
            yy += th + 4
        if lines:
            para(f, x + pad, yy, list(lines), w - 2 * pad, size)
    return h


def group(f, idx, x, y, w, h, title, cls="", fill="#FAFBFC"):
    s = (f'<rect x="{x}" y="{y:.1f}" width="{w}" height="{h:.1f}" rx="11" fill="{fill}" stroke="{RULE2}" '
         f'stroke-width="1.3" stroke-dasharray="7 5"/>')
    s += tline(x + 16, y + 23, words(title), 14, MUTED, bold=True)
    tx = x + 16 + sum(_wlen(wd, 14, True) for wd in words(title)) + tw(" ", 14) * len(words(title)) + 6
    f.insert(idx, s)
    for i, c in enumerate(cls):
        col = CLS[c][0]
        f.insert(idx + 1 + i, f'<rect x="{tx + i * 23:.1f}" y="{y + 8:.1f}" width="19" height="19" rx="4" fill="{col}"/>'
                              f'<text x="{tx + i * 23 + 9.5:.1f}" y="{y + 22:.1f}" font-size="12" font-weight="700" '
                              f'fill="#FFFFFF" text-anchor="middle">{c}</text>')
    f.maxy = max(f.maxy, y + h)


def header(f, num, title, sub=""):
    x = 40
    if num:
        f.add(f'<rect x="40" y="24" width="48" height="48" rx="9" fill="{INK}"/>'
              f'<text x="64" y="{57 if len(num) == 1 else 56}" font-size="{24 if len(num) == 1 else 20}" '
              f'font-weight="700" fill="#FFFFFF" text-anchor="middle">{esc(num)}</text>')
        x = 102
    f.add(tline(x, 50, words(title), 24, INK, bold=True))
    if sub:
        f.add(tline(x, 71, words(sub), 13.5, MUTED))
    f.add(f'<line x1="40" y1="90" x2="{f.w - 40}" y2="90" stroke="{RULE}" stroke-width="1.2"/>', 90)


def legend(f, y=None, cls="DHLG", optional=True, decision=True):
    y = (f.maxy + 22) if y is None else y
    f.add(f'<line x1="40" y1="{y - 8:.1f}" x2="{f.w - 40}" y2="{y - 8:.1f}" stroke="{RULE}" stroke-width="1"/>')
    x = 40
    f.add(tline(x, y + 15, words("Operation class:"), 13, MUTED, bold=True))
    x += 118
    for c in cls:
        badge(f, x, y, c, 20)
        lab = CLS[c][2]
        f.add(tline(x + 26, y + 15, words(lab), 13, INK), y + 22)
        x += 26 + tw(lab, 13) + 24
    if optional:
        f.add(f'<rect x="{x}" y="{y + 1}" width="30" height="18" rx="4" fill="#FFFFFF" stroke="{RULE2}" '
              f'stroke-width="1.4" stroke-dasharray="5 3"/>')
        f.add(tline(x + 37, y + 15, words("optional step"), 13, INK))
        x += 37 + tw("optional step", 13) + 24
    if decision:
        cx = x + 13
        f.add(f'<polygon points="{cx},{y} {cx + 13},{y + 10} {cx},{y + 20} {cx - 13},{y + 10}" fill="{PANEL}" '
              f'stroke="{INK}" stroke-width="1.3"/>')
        f.add(tline(x + 33, y + 15, words("decision"), 13, INK))
    f.maxy = max(f.maxy, y + 24)


def chip(f, x, y, w, lines, cls="", opt=False, size=13.5, fill="#FFFFFF", bold_first=True, h=None, center=False):
    """Small box with 1-3 lines and optional class badges at the right."""
    n = len(lines)
    hh = h or (14 + n * size * 1.32)
    dash = ' stroke-dasharray="6 4"' if opt else ""
    col = CLS[cls[0]][0] if cls else RULE2
    f.add(f'<rect x="{x}" y="{y:.1f}" width="{w}" height="{hh:.1f}" rx="7" fill="{fill}" stroke="{RULE2}" '
          f'stroke-width="1.4"{dash}/>', y + hh)
    if cls:
        f.add(f'<rect x="{x}" y="{y:.1f}" width="6" height="{hh:.1f}" rx="3" fill="{col}"/>')
    bw = 22 * len(cls)
    for i, c in enumerate(cls):
        badge(f, x + w - 8 - bw + i * 22 + 2, y + 7, c, 18)
    yy = y + (hh - n * size * 1.32) / 2 + size * 0.98
    for i, l in enumerate(lines):
        if center:
            f.add(tline(x + w / 2, yy, words(l), size, INK, bold=bold_first and i == 0, anchor="middle"))
        else:
            f.add(tline(x + 16, yy, words(l), size if i == 0 else size - 1, INK if i == 0 else MUTED,
                        bold=bold_first and i == 0))
        yy += size * 1.32
    return hh


def code(f, x, y, w, title, lines, size=12.5, fill="#FBFCFD", lh=1.5, title_size=13.5):
    """Monospace block. A line is a string or a list of (text, colour, bold) segments."""
    pad = 11
    th = title_size * 1.5 if title else 0
    h = pad + th + len(lines) * size * lh + pad - 4
    f.add(f'<rect x="{x}" y="{y:.1f}" width="{w}" height="{h:.1f}" rx="7" fill="{fill}" stroke="{RULE}" '
          f'stroke-width="1.3"/>', y + h)
    if title:
        f.add(tline(x + pad, y + pad + title_size * 0.95, words(title), title_size, MUTED, bold=True))
    yy = y + pad + th + size
    for line in lines:
        segs = [(line, INK, False)] if isinstance(line, str) else line
        sp = "".join(f'<tspan fill="{c}"{" font-weight=" + chr(34) + "700" + chr(34) if b else ""}>{esc(t)}</tspan>'
                     for t, c, b in segs)
        f.add(f'<text x="{x + pad}" y="{yy:.1f}" font-family="{MONO}" font-size="{size}" xml:space="preserve" '
              f'style="white-space:pre">{sp}</text>')
        yy += size * lh
    return h


def tree(f, x, y, nodes, size=12.5, row=25, indent=24, color=INK):
    """nodes: (depth, label, kind) with kind 's' structure element, 'a' artifact, 'n' note."""
    pos = []
    for i, (d, lab, kind) in enumerate(nodes):
        nx, ny = x + d * indent, y + i * row
        if d > 0:
            for j in range(i - 1, -1, -1):
                if nodes[j][0] == d - 1:
                    px, py = pos[j]
                    f.add(f'<path d="M{px + 8:.1f} {py + 19:.1f} V{ny + 9.5:.1f} H{nx:.1f}" fill="none" '
                          f'stroke="{RULE2}" stroke-width="1.3"/>')
                    break
        pos.append((nx, ny))
        if kind == "n":
            f.add(tline(nx, ny + 14, words(lab), size, MUTED, italic=True), ny + 19)
            continue
        wl = words(lab)
        wdt = sum(_wlen(wd, size, False) for wd in wl) + tw(" ", size) * (len(wl) - 1) + 20
        dash = ' stroke-dasharray="4 3"' if kind == "a" else ""
        fill = "#FFFFFF" if kind == "a" else CLS["H"][1]
        stroke = RULE2 if kind == "a" else "#D9B57A"
        f.add(f'<rect x="{nx:.1f}" y="{ny:.1f}" width="{wdt:.1f}" height="19" rx="4" fill="{fill}" stroke="{stroke}" '
              f'stroke-width="1.2"{dash}/>', ny + 19)
        f.add(tline(nx + 7, ny + 14, wl, size, color if kind != "a" else MUTED))
    return len(nodes) * row


# --------------------------------------------------------------------------------------
# Figure 00: overview
# --------------------------------------------------------------------------------------

def fig00():
    f = Fig("00_overview")
    header(f, None, "pdfa11y: processing pipeline overview",
           "Seven thesis stages with their engine steps, default technologies and the result each stage passes on")
    X1, W1, X2, W2, X3, W3 = 40, 250, 306, 412, 734, 226
    y = 104
    for xx, s in ((X1, "STAGE"), (X2, "DEFAULT TECHNOLOGIES (baseline / hybrid / preserve)"), (X3, "PASSES ON")):
        f.add(tline(xx, y + 12, words(s), 11.5, MUTED, bold=True))
    y += 22
    y += iobar(f, 40, y, 920, "INPUT", "source.pdf",
               ["Any PDF (born-digital, scanned, already tagged); stored read-only and identified by SHA-256."])
    rows = [
        ("1", "PDF Parsing", "parse · text_recovery",
         [("D", "`pikepdf_parser`: metadata, fonts, existing structure tree, page features"),
          ("L", "OCR only for pages that need it: RapidOCR (PP-OCRv6 tiny, D73) → PaddleOCR → Tesseract → none")],
         ["DocumentIR: metadata, fonts, page features, tagging state, profile", "working PDF (+ invisible OCR text)"]),
        ("2", "Layout and Feature Extraction", "layout",
         [("D", "`pdfminer_grounded`: the pikepdf operator list drives pdfminer"),
          ("H", "word spans, lines, XY-cut regions and columns")],
         ["grounded spans, lines, graphics, regions; content digest per page"]),
        ("R", "Router (pipeline auto only)", "after layout",
         [("H", "rules R0–R4 on document features choose **preserve**, **hybrid**, **figures**, **baseline_title** "
                "(baseline + GenAI title, if an LLM is available) or **baseline**; the chosen pipeline continues "
                "after layout")],
         ["route decision + reason"]),
        ("3", "Document Structure Analysis", "structure",
         [("H", "`rule_based` (baseline)"),
          ("HG", "`llm_refine`: rules, then LLM roles and page order (hybrid)"),
          ("L", "`tableformer_tables`: TableFormer cells on OCR pages (all rebuild pipelines, D72)"),
          ("G", "`genai_tables`: LLM table cells behind drawn cues (hybrid)"),
          ("D", "`existing_tags`: keep a usable tree (preserve)")],
         ["element tree (roles, nesting, order) that references IR IDs only"]),
        ("4", "Semantic Tagging and Enrichment", "enrich (chain)",
         [("HL", "`rule_semantics`: language (lingua), title chain, caption-based alt text"),
          ("G", "`genai_title`: a title only where none is usable (figures, hybrid, baseline_title)"),
          ("D", "`contrast_repair`: text colour moved away from a uniform background (baseline, hybrid)"),
          ("LG", "`formula_recognition`: PP-DocLayout, PP-FormulaNet; VLM in hybrid"),
          ("G", "`genai_alt_text`: VLM alt text (hybrid, preserve)"),
          ("G", "`genai_long_description`: details of complex figures (hybrid, preserve)"),
          ("H", "`navigation_links`: invisible cross-reference and footnote links; dead links removed"),
          ("H", "`strikethrough`: struck-out words → Span with LineThrough and ActualText (D74)"),
          ("D", "`word_spaces`: ActualText where word gaps have no space character (D52, D69)")],
         ["Lang, title, /Alt, contrast fill colours, Formula (LaTeX, MathML), link targets, struck spans, "
          "ActualText with word spaces"]),
        ("5", "Structure Tree Construction and Reading Order", "write",
         [("D", "`pikepdf_struct_writer`: marked content, structure tree, ParentTree; modes rebuild / preserve")],
         ["tagged PDF; reading order = order of the tree"]),
        ("6", "Accessibility Remediation", "write · conformance_gate",
         [("D", "`ua_fixups`, `tounicode`, `footnotes`, `ua2`: repairs aimed at single veraPDF rules"),
          ("D", "`conformance_gate`: PDF/UA identifier only after 0 veraPDF failures")],
         ["output.pdf, write_mapping.json"]),
        ("7", "Validation and Evaluation", "validate · pdfeval",
         [("D", "`structural_checks` S01–S15, `verapdf`, `ground_truth`"),
          ("D", "after every run: deterministic part of pdfeval (T, integrity) as a separate program"),
          ("DG", "pdfeval on its own call: 43 requirements, T, S, Q with semantic rules")],
         ["evaluation_report.json, verapdf_report.json, pdfeval_report.json / .html"]),
    ]
    y += 6
    prev_bottom = None
    for num, name, eng, techs, res in rows:
        y += 22
        router = num == "R"
        # measure
        th = 0
        for cl, t in techs:
            th += max(22, para(None, 0, 0, [t], W2 - 16 - len(cl) * 23 - 8, 14, draw=False)) + 6
        rh = para(None, 0, 0, res, W3 - 20, 13.5, draw=False)
        engl = f"`{eng}`" if not router else eng
        nh0 = para(None, 0, 0, [name], W1 - 64, 15.5, bold=True, draw=False)
        eh = para(None, 0, 0, [engl], W1 - 64, 13, draw=False)
        nh = nh0 + eh + 2
        h = max(th + 14, rh + 22, nh + 18, 62)
        if prev_bottom is not None:
            arrow(f, [(X1 + 32, prev_bottom + 1), (X1 + 32, y - 1)])
        # row band
        f.add(f'<rect x="{X1}" y="{y:.1f}" width="{X3 + W3 - X1}" height="{h:.1f}" rx="9" fill="{PANEL}" '
              f'stroke="{RULE}" stroke-width="1"/>', y + h)
        # stage cell
        if router:
            cx, cy = X1 + 32, y + h / 2
            f.add(f'<polygon points="{cx},{cy - 22} {cx + 22},{cy} {cx},{cy + 22} {cx - 22},{cy}" fill="#FFFFFF" '
                  f'stroke="{INK}" stroke-width="1.6"/>')
            f.add(tline(cx, cy + 5, words("R"), 14, INK, bold=True, anchor="middle"))
        else:
            f.add(f'<rect x="{X1 + 14}" y="{y + h / 2 - 18:.1f}" width="36" height="36" rx="7" fill="{INK}"/>'
                  f'<text x="{X1 + 32}" y="{y + h / 2 + 6.5:.1f}" font-size="19" font-weight="700" fill="#FFFFFF" '
                  f'text-anchor="middle">{num}</text>')
        ny = y + (h - nh) / 2
        para(f, X1 + 62, ny, [name], W1 - 64, 15.5, bold=True)
        para(f, X1 + 62, ny + nh0 + 2, [engl], W1 - 64, 13, color=MUTED)
        # technologies
        ty = y + (h - th) / 2 + 3
        for cl, t in techs:
            for i, c in enumerate(cl):
                badge(f, X2 + i * 23, ty, c, 20)
            hh = para(f, X2 + len(cl) * 23 + 6, ty + 1, [t], W2 - 16 - len(cl) * 23 - 8, 14)
            ty += max(22, hh) + 6
        # result cell
        f.add(f'<rect x="{X3}" y="{y + 8:.1f}" width="{W3 - 10}" height="{h - 16:.1f}" rx="6" fill="#FFFFFF" '
              f'stroke="{RULE}" stroke-width="1"/>')
        arrow(f, [(X3 - 14, y + h / 2), (X3 - 2, y + h / 2)])
        para(f, X3 + 10, y + (h - rh) / 2, res, W3 - 30, 13.5)
        prev_bottom = y + h
        y += h
    y += 22
    arrow(f, [(X1 + 32, prev_bottom + 1), (X1 + 32, y - 1)])
    y += iobar(f, 40, y, 920, "RESULT", "Run directory with the remediated PDF and its evidence",
               ["`output.pdf` · `ir.json` · `snapshots/` · `manifest.json` · `execution_report.json` · "
                "`evaluation_report.json` · `verapdf_report.json` · `pdfeval_report.json` · `write_mapping.json` · "
                "`ai_calls.json`"])
    y += 18
    cw = (920 - 2 * 14) / 3
    hs = []
    items = [
        ("Engine (every step)", ["• condition `when` and capability check", "• fallback chain, recorded as Decision",
                                 "• failed optional step → rollback", "• IR validation after layout, structure, enrich",
                                 "• cache for parse, text_recovery, layout", "• IR snapshot after each step"]),
        ("Grounding invariant", ["• proposals may only reference existing IR primitives (span, line, graphic, "
                                 "annotation IDs)", "• the writer compares the operator digest and refuses to write "
                                 "on mismatch", "• invented text has nothing to bind to"]),
        ("AI gateway (GenAI steps)", ["• roles llm and vlm",
                                      "• consent flag for remote providers", "• budget caps (credits, USD)",
                                      "• JSON schema validation", "• ledger without document text"]),
    ]
    for i, (t, ls) in enumerate(items):
        hs.append(panel(None, 0, 0, cw, t, ls, draw=False))
    hh = max(hs)
    for i, (t, ls) in enumerate(items):
        panel(f, 40 + i * (cw + 14), y, cw, t, ls)
    f.maxy = max(f.maxy, y + hh)
    legend(f, optional=False, decision=True)
    return f


# --------------------------------------------------------------------------------------
# Figure 01: PDF parsing
# --------------------------------------------------------------------------------------

def fig01():
    f = Fig("01_pdf_parsing")
    header(f, "1", "PDF Parsing",
           "Engine steps `parse` (adapter `pikepdf_parser`) and optional `text_recovery` · reads the source, "
           "never modifies it")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "source.pdf",
               ["Immutable copy in content-addressed storage (`storage/sources/<sha256>.pdf`)."])
    X, W = 58, 532
    y = vgap(f, X + 25, y, 30)
    gi, gy = f.mark(), y - 4
    y += 36
    steps = [
        ("Open and identify", "D",
         ["pikepdf: SHA-256, PDF version, page count, encryption, producer. Password-protected files stop with an "
          "error."]),
        ("Read metadata and fonts", "D",
         ["Info + XMP: title, language, `pdfuaid`, `DisplayDocTitle`, outlines.",
          "Fonts: subtype, embedded, ToUnicode, pages."]),
        ("Read the existing structure tree", "D",
         ["`StructTreeRoot` → `original_elements`; MCIDs resolved per page and via the ParentTree."]),
        ("Measure page features", "D",
         ["One grounded pdfminer pass per page (operators from pikepdf), fields on the right."]),
        ("Classify pages", "H",
         ["**scanned**: image coverage ≥ 0.5 and < 10 visible characters",
          "**needs OCR**: scanned and < 10 invisible characters"]),
        ("Assess the existing tags", "D",
         ["`tagging.usable` only if all checks on the right pass; every failed check is stored in "
          "`tagging.problems`."]),
        ("Profile the document", "D", ["`profile.category` = born_digital | scanned | mixed | empty"]),
    ]
    ys = []
    for i, (t, c, b) in enumerate(steps, 1):
        if i > 1:
            y = vgap(f, X + 25, y, 16)
        h = card(f, X, y, W, i, t, c, b)
        ys.append((y, h))
        y += h
    PX, PW = 616, 326
    # panel A: page features (step 4)
    pa = ["`char_count`: visible characters", "`invisible_text_chars`: render mode 3",
          "`image_coverage`: share of the page covered by images", "`has_existing_mcids`",
          "text outside marked content", "", "→ `is_scanned`, `needs_ocr` (step 5)"]
    ha = panel(None, 0, 0, PW, "Page features (per page)", pa, draw=False)
    s4y, s4h = ys[3]
    ay = max(ys[1][0], s4y + s4h / 2 - ha / 2)
    panel(f, PX, ay, PW, "Page features (per page)", pa)
    arrow(f, [(X + W + 2, s4y + s4h / 2), (PX - 2, s4y + s4h / 2)], dashed=True, head=False)
    # panel B: usability checks (step 6)
    pb = ["✓ ParentTree maps every MCID back", "✓ no content MCID missing in the tree",
          "✓ no tree MCID missing in the content", "✓ ≥ 99 % of text pages carry MCIDs",
          "✓ no visible glyph outside marked content", "✓ structure elements exist",
          "✓ non-standard roles have a RoleMap entry"]
    hb = panel(None, 0, 0, PW, "Checks for a usable existing tree", pb, draw=False)
    s6y, s6h = ys[5]
    by = max(ay + ha + 16, s6y + s6h / 2 - hb / 2)
    panel(f, PX, by, PW, "Checks for a usable existing tree", pb)
    arrow(f, [(X + W + 2, s6y + s6h / 2), (PX - 2, s6y + s6h / 2)], dashed=True, head=False)
    y = max(y, by + hb) + 16
    group(f, gi, 40, gy, 920, y - gy, "parse · PikePDFParser", "D")
    # decision
    y += 28
    arrow(f, [(X + 25, ys[-1][0] + ys[-1][1] + 1), (X + 25, y + 4), (300, y + 4), (300, y + 22)])
    cy = y + 22 + 46
    diamond(f, 300, cy, 300, 92, ["Any page with", "**needs OCR**?"], 14.5)
    # "no" path on the right
    arrow(f, [(450, cy), (930, cy), (930, cy + 1)], head=False)
    tag(f, 470, cy - 8, "no: working PDF = source PDF", 13)
    y = cy + 46
    y = vgap(f, 300, y, 28)
    tag(f, 310, y - 10, "yes", 13)
    # OCR group
    gi2, gy2 = f.mark(), y
    y += 40
    cx0 = 62
    c1 = chip(f, cx0, y, 236, ["RapidOCR", "PP-OCRv6 tiny · fallback PaddleOCR"], "L")
    arrow(f, [(cx0 + 236 + 2, y + c1 / 2), (cx0 + 236 + 78, y + c1 / 2)], "fallback", (cx0 + 248, y + c1 / 2 - 8),
          lsize=12)
    c2 = chip(f, cx0 + 318, y, 236, ["Tesseract 5", "`deu+eng`, TSV word boxes"], "L")
    arrow(f, [(cx0 + 556, y + c2 / 2), (cx0 + 632, y + c2 / 2)], "fallback", (cx0 + 566, y + c2 / 2 - 8),
          lsize=12)
    c3 = chip(f, cx0 + 636, y, 196, ["none", "page keeps no text"], "", opt=True)
    note_y = y + c1 + 10
    text(f, cx0, note_y + 12, "Engine falls back if an engine is missing or crashes; recorded as Decision "
                              "(`capability`, `adapter_crashed`). Only pages with needs OCR, 300 dpi.", 12.5, MUTED)
    y = note_y + 24
    arrow(f, [(cx0 + 118, y), (cx0 + 118, y + 26)])
    arrow(f, [(cx0 + 436, y), (cx0 + 436, y + 14), (cx0 + 140, y + 14)], head=False)
    tag(f, cx0 + 128, y + 22, "word boxes", 12.5)
    y += 26
    h = card(f, cx0, y, 832, None, "pdfa11y writes the invisible text layer itself (`add_text_layer`)", "D",
             ["• embedded glyphless TrueType font as Type0 / Identity-H, so `.notdef` is never used; ToUnicode 1:1",
              "• render mode 3 (invisible); font size = box height; `Tz` scales each word to the box width; a real "
              "space after every word",
              "• result: a new working PDF; the original operators stay untouched"])
    y += h + 16
    group(f, gi2, 40, gy2, 870, y - gy2, "text_recovery · when: needs_ocr", "L")
    y += 26
    arrow(f, [(300, y - 26), (300, y - 1)])
    arrow(f, [(930, cy), (930, y - 1)])
    y += iobar(f, 40, y, 920, "RESULT", "DocumentIR (schema 1.3.0) + working PDF",
               ["• `source` · `metadata` · `fonts[]` · `pages[]` (size, rotation, boxes, annotations, features) · "
                "`tagging` (usable, problems) · `profile` · `original_elements`",
                "• drives the condition `needs_ocr`, the router rules R0, R1, R3 and the preserve path (only a "
                "usable tree can be preserved)"])
    legend(f)
    return f


# --------------------------------------------------------------------------------------
# Figure 02: layout and feature extraction
# --------------------------------------------------------------------------------------

def mini_ops(f, x, y, w):
    D = CLS["D"][0]
    lines = [
        [("#0  ", MUTED, False), ("BT", INK, False)],
        [("#1  ", MUTED, False), ("/F1 11 Tf", INK, False)],
        [("#2  ", MUTED, False), ("[(Results) -250 (show)] TJ", D, True)],
        [("#3  ", MUTED, False), ("ET", INK, False)],
        [("#4  ", MUTED, False), ("q 200 0 0 120 72 400 cm", INK, False)],
        [("#5  ", MUTED, False), ("/Im1 Do", D, True)],
        [("#6  ", MUTED, False), ("Q", INK, False)],
    ]
    h = code(f, x, y, w, "a · Operator list of one page (schematic)", lines, 12.5)
    text(f, x + 11, y + h - 10, "", 12)
    return h


def mini_glyphs(f, x, y, w):
    D, H = CLS["D"][0], CLS["H"][0]
    h = 150
    f.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" fill="#FBFCFD" stroke="{RULE}" stroke-width="1.3"/>',
          y + h)
    f.add(tline(x + 11, y + 22, words("b · Glyphs of operator #2 → word spans"), 13.5, MUTED, bold=True))
    gx, gy = x + 18, y + 44
    pos = []
    for i, ch in enumerate("Results"):
        f.add(f'<rect x="{gx}" y="{gy}" width="15" height="21" rx="2" fill="#FFFFFF" stroke="{D}" stroke-width="1.1"/>'
              f'<text x="{gx + 7.5}" y="{gy + 15.5}" font-size="13" text-anchor="middle" fill="{INK}">{ch}</text>')
        pos.append(gx)
        gx += 16
    a_end = gx - 1
    gx += 22
    b_start = gx
    for ch in "show":
        f.add(f'<rect x="{gx}" y="{gy}" width="15" height="21" rx="2" fill="#FFFFFF" stroke="{D}" stroke-width="1.1"/>'
              f'<text x="{gx + 7.5}" y="{gy + 15.5}" font-size="13" text-anchor="middle" fill="{INK}">{ch}</text>')
        gx += 16
    b_end = gx - 1
    f.add(f'<path d="M{a_end + 3} {gy + 10} H{b_start - 3}" stroke="{H}" stroke-width="1.4" '
          f'marker-end="url(#ah)" fill="none"/>')
    f.add(tline(a_end + 2, gy - 6, words("-250 = 0.25 em"), 11, H))
    sy = gy + 30
    for xs, xe, lab in ((x + 15, a_end + 3, "span A · op 2 · glyphs 0–6"), (b_start - 3, b_end + 3, "span B · op 2 · 7–10")):
        f.add(f'<rect x="{xs}" y="{sy}" width="{xe - xs}" height="14" rx="3" fill="{CLS["H"][1]}" stroke="{H}" '
              f'stroke-width="1.2"/>')
    f.add(tline(x + 15, sy + 32, words("span A: op #2, glyphs 0–6 · span B: op #2, glyphs 7–10"), 12, INK))
    f.add(tline(x + 15, sy + 50, words("gap > 0.18 em → new span"), 12, H))
    return h


def mini_lines(f, x, y, w):
    H = CLS["H"][0]
    h = 128
    f.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" fill="#FBFCFD" stroke="{RULE}" stroke-width="1.3"/>',
          y + h)
    f.add(tline(x + 11, y + 22, words("c · Word spans → lines"), 13.5, MUTED, bold=True))
    rows = [[48, 70, 36, 58, 44], [62, 30, 74, 40]]
    yy = y + 40
    for r, widths in enumerate(rows):
        xx = x + 22
        for k, wd in enumerate(widths):
            dy = -4 if (r == 1 and k == 2) else 0
            f.add(f'<rect x="{xx}" y="{yy + 5 + dy}" width="{wd}" height="13" rx="2.5" fill="{CLS["H"][1]}" '
                  f'stroke="{H}" stroke-width="1.1"/>')
            xx += wd + 7
        f.add(f'<rect x="{x + 16}" y="{yy}" width="{xx - x - 22 + 3}" height="25" rx="4" fill="none" stroke="{H}" '
              f'stroke-width="1.2" stroke-dasharray="4 3"/>')
        yy += 32
    f.add(tline(x + 15, yy + 14, words("line = spans with ≥ 50 % vertical overlap"), 12, H))
    return h


def mini_xycut(f, x, y, w):
    H = CLS["H"][0]
    h = 214
    f.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" fill="#FBFCFD" stroke="{RULE}" stroke-width="1.3"/>',
          y + h)
    f.add(tline(x + 11, y + 22, words("d · Recursive XY-cut → regions, base order"), 13.5, MUTED, bold=True))
    px, py, pw, ph = x + 18, y + 36, 150, 166
    f.add(f'<rect x="{px}" y="{py}" width="{pw}" height="{ph}" fill="#FFFFFF" stroke="{RULE2}" stroke-width="1.3"/>')
    # heading
    f.add(f'<rect x="{px + 14}" y="{py + 12}" width="{pw - 28}" height="11" rx="2" fill="{INK}" opacity="0.75"/>')
    # columns
    for col in range(2):
        cx = px + 12 + col * 68
        for k in range(8):
            wd = 58 if k % 3 != 2 else 44
            f.add(f'<rect x="{cx}" y="{py + 40 + k * 14}" width="{wd}" height="7" rx="1.5" fill="{MUTED}" '
                  f'opacity="0.55"/>')
    # cuts
    f.add(f'<line x1="{px + 4}" y1="{py + 32}" x2="{px + pw - 4}" y2="{py + 32}" stroke="{H}" stroke-width="1.6" '
          f'stroke-dasharray="5 3"/>')
    f.add(f'<line x1="{px + 75}" y1="{py + 36}" x2="{px + 75}" y2="{py + ph - 6}" stroke="{H}" stroke-width="1.6" '
          f'stroke-dasharray="5 3"/>')
    for n, (cx, cy) in enumerate(((px + pw - 2, py + 10), (px + 40, py + ph - 9), (px + 108, py + ph - 9)), 1):
        f.add(f'<circle cx="{cx}" cy="{cy}" r="9" fill="{H}"/><text x="{cx}" y="{cy + 4.3}" font-size="12" '
              f'font-weight="700" fill="#FFFFFF" text-anchor="middle">{n}</text>')
    tx = px + pw + 16
    para(f, tx, py + 4, ["1st cut: horizontal (no vertical gutter crosses the heading)",
                         "2nd cut: vertical gutter ≥ 1.2 em",
                         "leaf order 1 → 2 → 3 = base reading order"], x + w - tx - 8, 12.5, color=INK)
    return h


def fig02():
    f = Fig("02_layout_extraction")
    header(f, "2", "Layout and Feature Extraction",
           "Engine step `layout` · adapter `pdfminer_grounded` (`grounded.py`, `pdfminer_layout.py`, `xycut.py`)")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "Working PDF + DocumentIR from stage 1",
               ["Page geometry and features; the existing structure tree as `original_elements`."])
    X, W = 40, 530
    y = vgap(f, X + 25, y, 28)
    top = y
    steps = [
        ("Check the text direction", "H",
         ["Pages whose glyphs are mostly perpendicular are analysed in unrotated user space "
          "(Decision `layout.unrotated_space`)."]),
        ("Parse the content stream", "D",
         ["pikepdf turns each page's content stream into an operator list. Its SHA-256 digest is stored as "
          "`content_digest` for the writer. (a)"]),
        ("Interpret exactly these operators", "D",
         ["pdfminer's interpreter is driven with the pikepdf list (own interpreter and device). Every glyph, image, "
          "path and shading keeps the index of the operator that painted it; glyph positions inside the operands "
          "are kept as `OpCharMap`."]),
        ("Group glyphs into word spans", "H",
         ["A gap > 0.18 em (`word_gap_em`) starts a new span. A span records `op_index`, glyph range, font, size, "
          "bold/italic, existing MCID, Form XObject, invisible, `unicode_ok`. (b)"]),
        ("Build lines", "H", ["Spans with ≥ 50 % vertical overlap (`line_overlap`) form a line. (c)"]),
        ("Find regions and columns", "H",
         ["Recursive XY-cut. A vertical gutter ≥ 1.2 em (`col_gap_em`) is preferred over horizontal cuts, so "
          "columns are not interleaved. The leaf order is the base reading order. (d)"]),
        ("Ground the existing structure", "D",
         ["Original structure elements are linked to spans through their MCIDs."]),
    ]
    for i, (t, c, b) in enumerate(steps, 1):
        if i > 1:
            y = vgap(f, X + 25, y, 16)
        y += card(f, X, y, W, i, t, c, b)
    left_bottom = y
    RX, RW = 596, 364
    ry = top
    ry += mini_ops(f, RX, ry, RW) + 12
    ry += mini_glyphs(f, RX, ry, RW) + 12
    ry += mini_lines(f, RX, ry, RW) + 12
    ry += mini_xycut(f, RX, ry, RW)
    y = max(left_bottom, ry) + 16
    h = chip(f, X, y, 920, ["Engine: IR validation (`validate_ir`) after the step; an invalid IR fails the stage and "
                            "is never written"], "D", size=13.5, bold_first=False)
    arrow(f, [(X + 25, left_bottom + 1), (X + 25, y - 1)])
    y += h + 24
    arrow(f, [(X + 25, y - 24), (X + 25, y - 1)])
    y += iobar(f, 40, y, 920, "RESULT", "Grounded primitives per page in the IR",
               ["• `spans` (word level) · `lines` · `graphics` (images, paths, shadings) · `regions` · "
                "`content_digest` · `layout_rotation`",
                "• every span ↔ (page, `op_index`, glyph range): later stages refer to these IDs, and the writer can "
                "tag exactly these glyphs"])
    legend(f, optional=False, decision=False)
    return f


# --------------------------------------------------------------------------------------
# Figure 03a: rule-based structure analysis
# --------------------------------------------------------------------------------------

def fig03a():
    f = Fig("03a_structure_rule_based")
    header(f, "3", "Document Structure Analysis: rule-based",
           "Engine step `structure` · adapter `rule_based` (`_Analyzer.analyze`) · default in baseline, base of hybrid")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "Layout IR",
               ["Spans, lines, graphics, regions (base reading order), annotations, page features."])
    X, W = 40, 540
    y = vgap(f, X + 25, y, 28)
    top = y
    steps = [
        ("Detect artifacts", "H",
         ["• content completely outside the visible page area → `Layout` artifact (D51)",
          "• lines in the top/bottom 7 % band repeating on ≥ 2 pages (digits normalised), matching a page-number "
          "pattern, or a single “running title + page number” line (D58) → `Pagination`",
          "• author `/Artifact` text inside a Form XObject stays an artifact",
          "• margin graphics, repeated images, background shadings"]),
        ("Detect tables", "H",
         ["Ruled tables from pdfplumber (lines strategy) with row and column spans; header row = first row with "
          "all cells bold, or a ruled background. Tables on scanned pages: the later step `tableformer_tables` "
          "(figure 3b, D72)."]),
        ("Detect figures", "H",
         ["Raster images > 0.4 % of the page; vector clusters of ≥ 4 paths and ≥ 2500 pt²; a cluster absorbs at "
          "most 150 characters of text. A line of glyph-sized paths in the text (outlined equation) is a Figure, then a "
          "formula candidate (D59). hybrid: single complex paths (logos) as candidates the VLM must confirm."]),
        ("Segment lines into blocks", "H", []),
        ("Classify blocks", "H", ["Headings, list items, captions, TOC entries (rules on the right)."]),
        ("Merge continuations", "H", ["Paragraphs split across columns or pages."]),
        ("Associate captions", "H", ["With the nearest figure or table."]),
        ("Build the tree", "H",
         ["One reading-ordered stream per page; `Sect` per heading; `L > LI > Lbl/LBody`; `TOC > TOCI`; "
          "`Table > TR > TH/TD`."]),
        ("Attach links", "H", ["Link annotations → `Link` elements over the covered words (OBJR in the writer)."]),
        ("Attach remaining content", "H", ["Content not yet owned by an element."]),
        ("Detect footnotes", "H",
         ["Small numbered paragraphs in the footnote area → `Note` with the number as `Lbl`; placed after the "
          "running text of their page (D55, D63, D68)."]),
        ("Reading order, list numbering", "H",
         ["`tree_ops.assign_reading_order`; the numbering type of each list from all its labels: “c.”, “i.” "
          "are letters unless a label such as “ii” follows (D74)."]),
    ]
    ys = []
    for i, (t, c, b) in enumerate(steps, 1):
        if i > 1:
            y = vgap(f, X + 25, y, 14)
        h = card(f, X, y, W, i, t, c, b, minh=44)
        ys.append((y, h))
        y += h
    left_bottom = y
    RX, RW = 604, 356
    rules = ["**Heading**: ≤ 3 lines and ≤ 160 characters, and font size ≥ 1.12 × body, or ≥ 90 % bold with size "
             "≥ 0.95 × body and no sentence-final punctuation. Text with a list marker only if numbered like “2.1” "
             "or larger than body text.",
             "Levels ranked by (size, bold), numbering depth (“2.1.3”) breaks ties; then first heading = H1, no "
             "skipped levels; in a run of headings larger than the first, a clearly smaller one is H2 (D48).",
             "",
             "**List item**: bullets (incl. PUA/Wingdings), enumerators, bare numbers; nesting from the x-position of "
             "the marker; same marker shape stays one list, also centred (D68).",
             "",
             "**Caption**: “Figure / Abbildung / Tabelle N”.",
             "",
             "**TOC entry**: dot leaders + page number, at least 3 entries; or page number first with an internal "
             "link (≥ 3 lines)."]
    s5y, s5h = ys[4]
    rh = panel(None, 0, 0, RW, "Classification rules (step 5)", rules, draw=False)
    ry = max(top, s5y + s5h / 2 - rh / 2)
    panel(f, RX, ry, RW, "Classification rules (step 5)", rules)
    arrow(f, [(X + W + 2, s5y + s5h / 2), (RX - 2, s5y + s5h / 2)], dashed=True, head=False)
    ty = ry + rh + 16
    nodes = [(0, "Document", "s"), (1, "Sect", "s"), (2, "H1", "s"), (2, "P", "s"), (2, "L", "s"), (3, "LI", "s"),
             (4, "Lbl", "s"), (4, "LBody", "s"), (2, "Figure  ↔  Caption", "s"), (2, "Table", "s"), (3, "TR", "s"),
             (4, "TH / TD", "s"), (1, "TOC → TOCI", "s"), (1, "Artifact (Pagination)", "a"),
             (2, "kept in the IR, never written as a tag", "n")]
    th = 34 + len(nodes) * 23 + 8
    f.add(f'<rect x="{RX}" y="{ty:.1f}" width="{RW}" height="{th}" rx="8" fill="#FBFCFD" stroke="{RULE}" '
          f'stroke-width="1.3"/>', ty + th)
    f.add(tline(RX + 12, ty + 22, words("Resulting element tree (schematic)"), 14.5, INK, bold=True))
    tree(f, RX + 16, ty + 34, nodes, 12.5, 23, 24)
    y = max(left_bottom, ty + th) + 26
    arrow(f, [(X + 25, left_bottom + 1), (X + 25, y - 1)])
    y += iobar(f, 40, y, 920, "RESULT", "Proposed logical structure in the IR (validated by the engine)",
               ["• `elements{}` + `root_id` (Document): role, children, content references (span, graphic, annotation "
                "IDs), `reading_order`, heading level, list and table attributes, caption link",
                "• every element carries `Provenance` (`rule:<name>`) and `Evidence`, so errors can be traced to the "
                "rule",
                "• artifacts are children of the root in the IR and are never written as structure elements"])
    legend(f, optional=False, decision=False)
    return f


# --------------------------------------------------------------------------------------
# Figure 03b: structure strategies
# --------------------------------------------------------------------------------------

def fig03b():
    f = Fig("03b_structure_strategies")
    header(f, "3", "Document Structure Analysis: strategies per pipeline",
           "The pipeline YAML chooses the `structure` adapter; all strategies produce the same kind of element tree")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "Layout IR (identical for all strategies)",
               ["Spans, lines, graphics, regions; existing tree as `original_elements` with `tagging.usable`."])
    y += 8
    LW, GAP = 296, 16
    xs = [40, 40 + LW + GAP, 40 + 2 * (LW + GAP)]
    lanes = [
        ("preserve", "`existing_tags`", "D", "used by pipeline preserve (router rule R1)", [
            ("Precondition", "D", ["Tree exists and `tagging.usable`; otherwise the step fails (CLI exit code 2)."]),
            ("Copy the tree", "D", ["`original_elements` → `elements`."]),
            ("Verified improvements", "H",
             ["• generic → specific role only where the rule-based analysis covers the same MCID content "
              "(overlap ≥ 0.95)", "• empty P → artifact",
              "• first table row → TH if ≥ 70 % of its cells look like headers",
              "• decorative Figure → artifact only at confidence ≥ 0.8"]),
            ("Report uncovered text", "D",
             ["Text outside the tree is reported (`structure.untagged_in_existing`, PER-06), not re-tagged."]),
        ], "Existing tree + verified changes → writer mode preserve", None),
        ("hybrid", "`llm_refine`", "HG", "used by pipeline hybrid (router rule R2)", [
            ("Rule-based analysis", "H", ["`rule_based` without sections (figure 3a)."]),
            ("Ask the LLM", "G",
             ["Top-level P, Caption and heading blocks in chunks of ≤ 120; one line per block "
              "`id | page | position | size | bold | role | text`, fenced as untrusted content."]),
            ("Accept or reject", "D",
             ["• role change: confidence ≥ 0.7",
              "• page order: only a permutation of all top-level blocks of the page, confidence ≥ 0.7",
              "• unknown IDs ignored; rejections recorded as Decisions"]),
            ("Normalise", "H", ["Sections and heading levels; a failed chunk keeps the rule result."]),
            ("TableFormer tables (`tableformer_tables`)", "L",
             ["Only pages with an OCR layer: Docling layout + TableFormer cells; the OCR words are placed by cell box "
              "(D72). Also in baseline and figures."]),
            ("LLM tables (`genai_tables`)", "G",
             ["Cells from text-segment IDs; kept only behind a drawn cue (rule, fill, caption, scan) (D31)."]),
        ], "Rule tree with accepted LLM changes → writer mode rebuild",
            "Measured: 98 of 110 order proposals rejected as non-permutations (benchmark, fh_hybrid)."),
        ("region-based", "external tools", "LG", "opendataloader, docling, doclayout_yolo, paddle_layout, "
                                                       "image_first", [
            ("Typed regions from a tool", "LG",
             ["OpenDataLoader, Docling, DocLayout-YOLO, PP-DocLayout in isolated processes; or the VLM "
              "(`vlm_page_structure`)."]),
            ("Match regions to lines", "H",
             ["Geometric overlap and text similarity (`SequenceMatcher`); tables come from the deterministic "
              "extractor."]),
            ("One owner per span", "D",
             ["Matched rule tables and the rule artifacts for author-marked /Artifact text in form XObjects are "
              "reserved first; unclaimed lines become a low-confidence P."]),
            ("Order and levels", "H",
             ["Detectors without reading order are ordered by XY-cut; heading levels normalised."]),
            ("Fallback", "D", ["Pages without a result fall back to the rule-based structure."]),
        ], "Grounded tree from typed regions → writer mode rebuild",
            "Status: implemented; region sources lost against `rule_based` on dev (benchmark 5.1); with Claude or "
            "gpt-5.5 the VLM path stays below hybrid (T 0.958 vs 0.971, benchmark 13)."),
    ]
    # measure lane heights
    tops = y
    bottoms = []
    for (name, adapter, cls, used, cards, result, note), lx in zip(lanes, xs):
        yy = tops
        # lane head
        col = CLS[cls[0]][0]
        hw = LW - 24 - 24 * len(cls) - 6
        nhh = para(None, 0, 0, [f"**{name}** · {adapter}"], hw, 15.5, draw=False)
        hh = 22 + nhh + para(None, 0, 0, [used], LW - 24, 12.5, draw=False) + 8
        f.add(f'<rect x="{lx}" y="{yy:.1f}" width="{LW}" height="{hh:.1f}" rx="8" fill="{CLS[cls[0]][1]}" '
              f'stroke="{col}" stroke-width="1.6"/>', yy + hh)
        para(f, lx + 12, yy + 9, [f"**{name}** · {adapter}"], hw, 15.5)
        for i, c in enumerate(cls):
            badge(f, lx + LW - 12 - 24 * len(cls) + i * 24, yy + 8, c, 20)
        para(f, lx + 12, yy + 13 + nhh, [used], LW - 24, 12.5, color=MUTED)
        yy += hh
        for i, (t, c, b) in enumerate(cards, 1):
            yy = vgap(f, lx + 25, yy, 18)
            yy += card(f, lx, yy, LW, i, t, c, b, size=13.5, tsize=15)
        yy = vgap(f, lx + 25, yy, 18)
        rh = panel(None, 0, 0, LW, None, [f"**{result}**"], size=13.5, draw=False)
        panel(f, lx, yy, LW, None, [f"**{result}**"], size=13.5, fill=RESULT_FILL, stroke=INK)
        yy += rh
        if note:
            yy += 8
            yy += para(f, lx + 4, yy, [note], LW - 8, 12.5, color=MUTED, italic=True)
        bottoms.append(yy)
    y = max(bottoms) + 26
    for lx, bt in zip(xs, bottoms):
        arrow(f, [(lx + LW / 2, bt + 4), (lx + LW / 2, y - 1)], dashed=True)
    y += iobar(f, 40, y, 920, "RESULT", "Element tree in the IR, same contract for all strategies",
               ["• references only existing IR primitives (span, line, graphic, annotation IDs); new text cannot enter",
                "• validated by the engine (`validate_ir`) before stage 4; every element carries Provenance and "
                "Evidence"])
    legend(f, optional=False, decision=False)
    return f


# --------------------------------------------------------------------------------------
# Figure 04: enrichment
# --------------------------------------------------------------------------------------

def fig04():
    f = Fig("04_enrichment")
    header(f, "4", "Semantic Tagging and Enrichment",
           "Engine stage `enrich`: a chain of steps that add attributes; none adds visible text "
           "(`contrast_repair` only changes colours)")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "Element tree from stage 3",
               ["Roles, order, figures with captions, metadata from stage 1."])
    X, W = 40, 580
    y = vgap(f, X + 25, y, 28)
    top = y
    steps = [
        ("rule_semantics", "HL", "always", False,
         ["• document language: the catalog `/Lang`, replaced when lingua contradicts it with confidence ≥ 0.9 over "
          "≥ 50 words (D37); otherwise lingua (restricted to the expected languages), stop words as fallback",
          "• passage `Lang`: from 6 words at confidence ≥ 0.9",
          "• title: metadata > cover display text (D35) > first H1 > largest line on page 1 > running header/footer "
          "(D57, from 3 words since D58) > file name; "
          "placeholders (“Untitled”, “Microsoft Word - …”, file names) rejected",
          "• alt text derived from the caption (`alt_text_fallback: caption`), flagged `needs_review`",
          "• very small or repeated images → artifact",
          "• paragraphs with lines in several languages → Span with /Lang per run (D33)"]),
        ("genai_title", "G", "figures, hybrid, baseline_title", True,
         ["• acts only when no usable title exists: file name, scanner ID, generic label, broken text (D64–D66, D71)",
          "• the LLM proposes a title from page 1; accepted only if its words are found in the text (≥ 0.6)",
          "• a cover or running title of ≤ 4 words may be refined; a metadata title is never replaced"]),
        ("contrast_repair", "D", "always (baseline, hybrid, image_first)", True,
         ["• text below 4.5:1 (3:1 large) on a uniform rendered background",
          "• colour moved away from the background (smallest mix with black/white); else reported",
          "• the writer sets it before the text operator and restores the original after it (D34)"]),
        ("formula_recognition", "LG", "when: maybe_formulas (figures > 0 or math-font characters > 0)", True,
         ["• PP-DocLayout finds formula boxes; boxes are matched to Figures or to the text inside the box",
          "• only on candidate pages: Figures that render mostly white, math fonts, math characters except arrows (D50)",
          "• LaTeX: PP-FormulaNet (baseline) or the VLM (hybrid); PP-FormulaNet in hybrid only if the VLM fails (D50)",
          "• `/Alt`: spoken text from the VLM or the rule reader `latex_speech`; MathML via latex2mathml",
          "• label “(1) …” → Caption of the formula; inline formulas (detector confidence ≥ 0.75) → Formula child "
          "of the P"]),
        ("genai_alt_text", "G", "when: has_figures", True,
         ["• per Figure: page render + crop + caption + surrounding text → JSON `{decorative, alt_text, "
          "figure_type, confidence, rationale}`",
          "• author alt text is never overwritten; caption-derived alt text is replaced",
          "• decorative only at confidence ≥ 0.85 and without caption; below 0.5 nothing is applied",
          "• requests built in document order, sent with up to 2 parallel calls, answers applied in order (D43)"]),
        ("genai_long_description", "G", "when: has_figures", True,
         ["• complex figures only: kind grid / chart / flow (VLM); photos, logos, illustrations unchanged",
          "• two readings with different framings (grid: 4 and 6 strips with the header repeated)",
          "• only facts on which both readings agree; labels checked against a text layer if present",
          "• text composed by the code, appended to /Alt; dropped facts announced (D32)"]),
        ("navigation_links", "H", "always", True,
         ["• invisible links (no border, no appearance stream) for cross-references (“Kapitel 3.2”, “Abbildung 4”), "
          "TOC lines and plain URLs / e-mail addresses",
          "• only unique targets; skipped and unresolved candidates are counted; written by the writer",
          "• existing TOC links: destination corrected by the writer when it misses the heading",
          "• footnote marks ↔ notes in both directions; links into missing pages retargeted or removed (D55, D67)"]),
        ("strikethrough", "H", "always (rebuild pipelines)", True,
         ["• page rendered at 150 dpi; in the middle band of each line a dark run of ≥ 8 line heights that crosses "
          "a word gap = strike line",
          "• struck words → Span with `TextDecorationType LineThrough` and ActualText “Gestrichen: … (Ende "
          "gestrichen)” (D74)"]),
        ("word_spaces", "D", "always (rebuild pipelines)", True,
         ["• word gaps drawn only by moving the text position (no space character) → ActualText = glyph text + "
          "spaces",
          "• only where exact: no reordering, no wide gaps, no glyphs without Unicode; runs between child elements "
          "get their own Span (D52, D69)"]),
    ]
    ys = []
    for i, (t, c, cond, opt, b) in enumerate(steps, 1):
        if i > 1:
            y = vgap(f, X + 25, y, 18)
        h = card(f, X, y, W, i, f"`{t}`", c, b, opt=opt, cond=cond)
        ys.append((y, h))
        y += h
    left_bottom = y
    RX, RW = 644, 316
    # matrix
    my = top
    rows = [("rule_semantics", "✓", "✓", "✓", "✓"), ("genai_title", "(✓)", "✓", "✓", "–"),
            ("contrast_repair", "✓", "✓", "✓", "–"),
            ("formula_recognition", "rules", "rules", "VLM", "–"),
            ("genai_alt_text", "–", "✓", "✓", "✓"), ("genai_long_description", "–", "✓", "✓", "✓"),
            ("navigation_links", "✓", "✓", "✓", "✓"), ("strikethrough", "✓", "✓", "✓", "–"),
            ("word_spaces", "✓", "✓", "✓", "–")]
    rowh = 46
    mh = 44 + 26 + len(rows) * rowh + 4
    f.add(f'<rect x="{RX}" y="{my:.1f}" width="{RW}" height="{mh}" rx="8" fill="{PANEL}" stroke="{RULE}" '
          f'stroke-width="1.3"/>', my + mh)
    f.add(tline(RX + 12, my + 24, words("Steps per pipeline"), 14.5, INK, bold=True))
    cxs = [RX + 50, RX + 122, RX + 194, RX + 268]
    for cx, s_ in zip(cxs, ("baseline", "figures", "hybrid", "preserve")):
        f.add(tline(cx, my + 54, words(s_), 12.5, MUTED, bold=True, anchor="middle"))
    for r, row in enumerate(rows):
        ry = my + 66 + r * rowh
        f.add(f'<line x1="{RX + 10}" y1="{ry:.1f}" x2="{RX + RW - 10}" y2="{ry:.1f}" stroke="{RULE}" '
              f'stroke-width="1"/>')
        f.add(tline(RX + 12, ry + 16, words(f"`{row[0]}`"), 12.5, INK))
        for k, v in enumerate(row[1:]):
            col = CLS["L"][0] if v == "✓" else (MUTED if v == "–" else INK)
            if len(v) > 3:
                f.add(tline(cxs[k], ry + 36, words(v), 12, INK, anchor="middle"))
            else:
                f.add(tline(cxs[k], ry + 37, words(v), 15, col, bold=v == "✓", anchor="middle"))
    py = my + mh + 16
    notes = ["• baseline includes baseline_title; (✓) = only in baseline_title",
             "• formula_recognition: rules = PP-DocLayout + PP-FormulaNet; VLM in hybrid",
             "• a failing optional step is rolled back to the IR before the step; the run becomes `partial`",
             "• GenAI proposals pass schema validation and confidence thresholds; rejections are recorded as "
             "Decisions (figure 09)",
             "• GenAI steps are never cached"]
    ph = panel(f, RX, py, RW, "Engine rules", notes)
    y = max(left_bottom, py + ph) + 26
    arrow(f, [(X + 25, left_bottom + 1), (X + 25, y - 1)])
    y += iobar(f, 40, y, 920, "RESULT", "Enriched IR",
               ["• document `Lang` and passage `Lang`; `metadata.title` with its source",
                "• `/Alt` per Figure, or Figure → artifact (decorative); `needs_review` where alt text comes from rules",
                "• `Formula` elements with LaTeX, MathML, `/Alt` and their label as Caption",
                "• generated link annotations with unique targets; struck spans (LineThrough); ActualText with word "
                "spaces; Provenance and Decisions for every change"])
    legend(f, decision=False)
    return f


# --------------------------------------------------------------------------------------
# Figure 05: structure tree construction
# --------------------------------------------------------------------------------------

def fig05():
    f = Fig("05_tree_construction")
    header(f, "5", "Structure Tree Construction and Reading Order",
           "Engine step `write` · adapter `pikepdf_struct_writer` · the only component that modifies PDF objects")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "Enriched IR + working PDF",
               ["Element tree with content references (span, graphic, annotation IDs) and `content_digest` per page."])
    y = vgap(f, 300, y, 26)
    h = card(f, 40, y, 920, None, "Choose the writer mode (`WriterParams.mode`)", "D",
             ["`rebuild` (baseline, hybrid) · `preserve` (preserve) · `metadata` (document level only) · `auto`: "
              "preserve if the existing tags are usable and ≥ 90 % of the elements come from the existing tree, "
              "otherwise rebuild. Before the mode-specific part, generated navigation links become Link annotations "
              "(`/Border [0 0 0]`, no appearance stream; not in `metadata` mode)."])
    y += h
    split = y
    LX, LW, RX, RW = 40, 580, 644, 316
    y = vgap(f, LX + 25, y, 26)
    tag(f, LX + 36, y - 9, "rebuild", 13, bold=True, color=INK)
    gi, gy = f.mark(), y
    y += 36
    steps = [
        ("Remove the existing structure", "D", ["Old tree and semantic marked content are stripped."]),
        ("Collect claims", "D",
         ["Per page and operator from the IR content references, the only source of grounding."]),
        ("Verify grounding", "D",
         ["Re-derive per-glyph byte maps; page digest ≠ IR `content_digest` → `GroundingError`, nothing is "
          "written."]),
        ("Rewrite the content streams (`tag_page`)", "D",
         ["• every painting operator in exactly one sequence: structure MCID or `/Artifact`",
          "• never across q/Q, BT/ET, BX/EX or existing BMC/BDC/EMC; never inside a path object",
          "• shared text operators split at glyph level (simple, Identity-H/V fonts); otherwise majority owner + "
          "warning"]),
        ("Create structure elements in reading order", "D",
         ["`/Alt`, `/ActualText`, `/Lang`, Figure `/BBox`, table attributes (Scope, ColSpan, RowSpan, Headers), "
          "`ListNumbering`."]),
        ("Build the ParentTree", "D",
         ["Page arrays indexed by MCID plus annotation keys; OBJR for links and annotations."]),
        ("Tag the remaining annotations", "D", ["Non-link annotations → `Annot`, widgets → `Form`."]),
    ]
    for i, (t, c, b) in enumerate(steps, 1):
        if i > 1:
            y = vgap(f, LX + 43, y, 14)
        y += card(f, LX + 18, y, LW - 36, i, t, c, b, size=14)
    y += 14
    group(f, gi, LX, gy, LW, y - gy, "rebuild: replace the tags", "D")
    left_bottom = y
    # preserve lane
    ry = vgap(f, RX + 25, split, 26)
    tag(f, RX + 36, ry - 9, "preserve", 13, bold=True, color=INK)
    pv = ["• the existing tree is kept",
          "• grounded changes to existing elements only: role (confidence ≥ 0.7), `/Alt`, `/ActualText`, `/Lang`, "
          "Figure `/BBox`",
          "• elements flagged in stage 3 → artifacts",
          "• untagged annotations tagged; untagged graphics → `/Artifact`",
          "• untagged text reported, not changed",
          "• new elements without an existing object are skipped"]
    ph = card(f, RX, ry, RW, None, "preserve: keep the tags", "D", pv, size=13.5, tsize=15)
    ry += ph + 14
    mh = card(f, RX, ry, RW, None, "metadata: document level only", "D",
              ["Content and structure untouched."], size=13.5, tsize=15)
    ry += mh
    y = max(left_bottom, ry) + 26
    arrow(f, [(LX + LW / 2, left_bottom + 1), (LX + LW / 2, y - 1)])
    arrow(f, [(RX + RW / 2, ry + 1), (RX + RW / 2, y - 1)])
    h = card(f, 40, y, 920, None, "Document level (all modes)", "D",
             ["MarkInfo, `/Lang`, XMP + Info title, `DisplayDocTitle`, `Tabs /S`, `/CIDSet` removed (not for "
              "PDF/A-1). Bookmarks from headings when the file has no outline or fewer than 50 % of its bookmarks are "
              "grounded on their target page (D38); titles rebuilt from the heading's spans (D39). In the code this "
              "runs after the repairs of stage 6, inside the same write step."])
    y += h + 26
    arrow(f, [(500, y - 26), (500, y - 1)])
    y += iobar(f, 40, y, 920, "RESULT", "Tagged PDF (before the stage-6 repairs) + write_mapping.json",
               ["• every painted object is marked content: structure MCID or artifact",
                "• structure tree in IR order = reading order; ParentTree and OBJR close the MCID ↔ element round trip",
                "• `write_mapping.json`: role, MCIDs and object per element; counters (split operators, conflicts)",
                "• example of the transformation: figure 05b"])
    legend(f, optional=False, decision=False)
    return f


def fig05b():
    f = Fig("05b_tree_construction_example")
    header(f, "5", "Structure Tree Construction: before and after (schematic)",
           "One page in rebuild mode: content stream, structure tree and ParentTree (`content_tagger.tag_page`, "
           "`pikepdf_writer._rebuild`)")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "Claims from the IR for this page",
               ["H1 = glyphs of “Results”, P = glyphs of “The data …” (same TJ operator), Figure = `/Im1 Do`, "
                "page number = Pagination artifact."])
    y += 14
    D, A = CLS["D"][0], MUTED
    before = ["BT /F1 11 Tf", "[(Results) -900 (The data show)] TJ", "ET", "q 200 0 0 120 72 400 cm", "/Im1 Do", "Q",
              "BT (Page 3) Tj ET"]
    after = [
        "BT /F1 11 Tf",
        [("/H1 <</MCID 0>> BDC", D, True), (" [(Results)] TJ ", INK, False), ("EMC", D, True)],
        [("/P <</MCID 1>> BDC", D, True), (" [-900 (The data …)] TJ ", INK, False), ("EMC", D, True)],
        "ET",
        "q 200 0 0 120 72 400 cm",
        [("/Figure <</MCID 2>> BDC", D, True), (" /Im1 Do ", INK, False), ("EMC", D, True)],
        "Q",
        [("/Artifact <</Type /Pagination>> BDC", A, True), (" BT (Page 3) Tj ET ", INK, False), ("EMC", A, True)],
    ]
    hb = code(f, 40, y, 330, "Content stream before", before, 12)
    ha = code(f, 386, y, 574, "after: every painted object in one sequence", after, 12)
    y += max(hb, ha) + 12
    tx_h = 6 * 24 + 44
    f.add(f'<rect x="40" y="{y:.1f}" width="330" height="{tx_h}" rx="7" fill="#FBFCFD" stroke="{RULE}" '
          f'stroke-width="1.3"/>', y + tx_h)
    f.add(tline(51, y + 22, words("Structure tree"), 13.5, MUTED, bold=True))
    tree(f, 56, y + 34, [(0, "StructTreeRoot", "s"), (1, "Document", "s"), (2, "H1 · MCID 0", "s"),
                         (2, "P · MCID 1", "s"), (2, "Figure · MCID 2 · /Alt", "s"),
                         (1, "Artifact: no structure element", "n")], 12, 24, 24)
    pt = [
        [("ParentTree /Nums [ 0 [ H1 P Figure ] ]", INK, False)],
        [("key 0 = page 0 (/StructParents 0)", MUTED, False)],
        [("array index = MCID → element", MUTED, False)],
        "",
        [("Reading order = order of the elements in", INK, False)],
        [("the tree = IR order from stage 3 (XY-cut,", INK, False)],
        [("rule tree, accepted LLM order, or the", INK, False)],
        [("existing tree in preserve)", INK, False)],
    ]
    code(f, 386, y, 574, "ParentTree: MCID → element (round trip)", pt, 12)
    y += tx_h + 22
    y += iobar(f, 40, y, 920, "RESULT", "Tagged page",
               ["• the shared TJ operator is split at a glyph boundary into two sequences (H1, P); rendering is "
                "unchanged because text-space advances are cumulative",
                "• the image gets its own sequence inside q/Q; the page number becomes a Pagination artifact",
                "• MCID 0, 1, 2 point to H1, P, Figure through the ParentTree; artifacts have no structure element"])
    legend(f, optional=False, decision=False)
    return f


# --------------------------------------------------------------------------------------
# Figure 06: accessibility remediation
# --------------------------------------------------------------------------------------

def fig06():
    f = Fig("06_remediation")
    header(f, "6", "Accessibility Remediation",
           "Modules inside the `write` step (order as in `PikePDFStructWriter.run`) and the separate step "
           "`conformance_gate`")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "Written PDF object graph from stage 5 (still in memory)",
               ["Each repair is deterministic, targets one veraPDF / Matterhorn condition, changes nothing visible and "
                "is counted in `write_mapping.json`."])
    X, W = 40, 920
    y = vgap(f, X + 25, y, 26)
    steps = [
        ("`footnotes.py` (preserve mode only)", "D", False,
         ["`Lbl` for the note number; Link + `/Ref` from the reference mark to the Note; one Note per footnote."]),
        ("`ua_fixups.py`: structure", "D", False,
         ["LI children into LBody (7.2-20) · short table rows completed by geometry or ColSpan (7.2-42/43) · "
          "TH Scope (7.5-1) · skipped heading levels closed up (7.4.2-1) · Caption placement (UA-2 8.2.5.27) · "
          "P around Hn · single Document root (UA-2 8.2.5.2) · orphan MCIDs in Form XObjects · painting "
          "operators without a path removed (ISO 32000-2 8.2) · embedded files get /F and /UF (7.11)"]),
        ("`ua_fixups.py`: objects and fonts", "D", False,
         ["annotation `/Contents` (7.18.1-2, 7.18.5-2) · optional-content names (7.10) · Type 1 `/CharSet` removed "
          "(7.21.4.2) · `.notdef` references removed, advance kept by a TJ offset (7.21.8) · missing font programs "
          "embedded from a same-family subset or an installed font with the same PostScript name, if the widths "
          "match and `fsType` allows (7.21.4.1) · non-embedded standard fonts get a Liberation subset only if every "
          "shown glyph keeps its advance width (D30)"]),
        ("`tounicode.py` (called from `ua_fixups`)", "DL", False,
         ["ToUnicode CMaps for Identity-encoded TrueType CID fonts and simple fonts. Sources in order: font `cmap` → "
          "`post` glyph names → Mac standard order, the last accepted only if OCR of the rendered glyphs agrees "
          "≥ 0.85 (7.21.7). Incomplete ToUnicode of Type 1 fonts completed from glyph names present in the program. Wingdings / Symbol PUA values → Unicode (UA-2 8.4.3)."]),
        ("Document level (stage 5)", "D", False,
         ["MarkInfo, Lang, title, DisplayDocTitle, Tabs, bookmarks, `/CIDSet` removal; an unverified `pdfuaid` "
          "claim already in the file is removed."]),
        ("`ua2.py` (only when the target is PDF/UA-2, i.e. PDF 2.0 input)", "D", False,
         ["Namespaces and `/NS` · RoleMap resolution · Note → FENote · structure destinations `/SD` · TOCI `/Ref` · "
          "MathML associated files for formulas"]),
        ("Check the marked-content state", "D", False,
         ["No marked content inside path objects, balanced BDC/EMC; violations → stage status `partial`."]),
        ("Save `output.pdf`", "D", False, ["PDF 2.0 when the target is PDF/UA-2."]),
    ]
    for i, (t, c, opt, b) in enumerate(steps, 1):
        if i > 1:
            y = vgap(f, X + 25, y, 14)
        fill = PANEL if t.startswith("Document level") else "#FFFFFF"
        y += card(f, X, y, W, i, t, c, b, opt=opt, fill=fill, size=14)
    # conformance gate
    y += 26
    arrow(f, [(X + 25, y - 26), (X + 25, y - 1)])
    gi, gy = f.mark(), y
    y += 40
    c1 = chip(f, 60, y, 250, ["Candidate copy", "+ `pdfuaid:part` 1, or 2 (rev 2024)"], "D")
    arrow(f, [(312, y + c1 / 2), (346, y + c1 / 2)])
    c2 = chip(f, 348, y, 250, ["veraPDF on the candidate", "profile ua1 (PDF 1.x) / ua2 (PDF 2.0)"], "D")
    arrow(f, [(600, y + c2 / 2), (634, y + c2 / 2)])
    dcx, dcy = 730, y + c2 / 2
    diamond(f, dcx, dcy, 190, 84, ["0 failed", "rules?"], 14)
    yes_y = dcy + 42 + 40
    arrow(f, [(dcx + 95, dcy), (870, dcy), (870, yes_y - 1)])
    tag(f, 880, dcy + 22, "yes", 12.5)
    ch1 = chip(f, 610, yes_y, 330, ["candidate replaces output.pdf", "PDF/UA identification claimed"], "D",
               fill=RESULT_FILL)
    arrow(f, [(dcx, dcy + 42), (dcx, dcy + 58), (265, dcy + 58), (265, yes_y - 1)])
    tag(f, 276, yes_y - 10, "no", 12.5)
    ch2 = chip(f, 60, yes_y, 470, ["candidate deleted, no claim", "blocking rules listed; also when veraPDF is missing"],
               "D")
    y = yes_y + max(ch1, ch2) + 16
    group(f, gi, 40, gy, 920, y - gy, "conformance_gate · separate write step", "D")
    y += 26
    arrow(f, [(500, y - 26), (500, y - 1)])
    y += iobar(f, 40, y, 920, "RESULT", "Repaired output.pdf",
               ["• repairs counted per module in `write_mapping.json`; Decision `writer.ua_fixups`",
                "• PDF/UA identification (`pdfuaid`) only if veraPDF reported 0 failed rules for exactly this file",
                "• this covers machine-checkable rules only, not alt-text quality or reading order"])
    legend(f, optional=False)
    return f


# --------------------------------------------------------------------------------------
# Figure 07: validation and evaluation
# --------------------------------------------------------------------------------------

def fig07():
    f = Fig("07_validation_evaluation")
    header(f, "7", "Validation and Evaluation",
           "Engine stage `validate` (internal feedback) and the separate package `pdfeval` (independent scoring)")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "output.pdf (+ the original source PDF for pdfeval)",
               ["Validation always runs on the written PDF, never on the IR."])
    LW = 448
    xs = [40, 512]
    y += 8
    lanes = [
        ("Internal validation (pdfa11y)", "`adapters/validation/`, catalogue of 23 internal requirements", [
            ("`structural_checks`", "D", False,
             ["S01–S15 on an independent re-parse (no writer imports): tree and MarkInfo, roles, MCID ↔ ParentTree ↔ "
              "OBJR, all content tagged or artifact, Figure alt, headings, paragraphs, lists, tables, links, "
              "language, title, fonts, bookmarks, text on image pages"]),
            ("`verapdf`", "D", True,
             ["Official rules; profile `auto` = ua1 for PDF 1.x, ua2 for PDF 2.0; failed rules with clause, test and "
              "check count; the conformance gate's run is reused for byte-identical output (D42)"]),
            ("`ground_truth`", "D", True,
             ["Only with a dataset manifest: heading F1 and order, language, list / table / figure counts"]),
            ("Aggregate", "D", False,
             ["Status per requirement: pass, fail, warning, not_applicable, not_tested, not_run, unsupported, "
              "inconclusive; disagreeing methods listed as conflicts"]),
            ("pdfeval hook (after every run)", "D", True,
             ["`pdfeval_runner` starts the deterministic part of pdfeval as a separate program on the output and "
              "the original; T, integrity and failing requirements go into the run metrics (switch: `pdfeval: false`)"]),
        ], "`evaluation_report.json` · `verapdf_report.json` · `pdfeval_report.json` / `.html`"),
        ("Independent evaluation (pdfeval)", "imports nothing from pdfa11y; 43 thesis requirements, 116 rules", [
            ("Integrity check", "D", False,
             ["Rendered pages (pixels) and visible words compared with the original"]),
            ("62 deterministic + 18 veraPDF rules", "D", False,
             ["Structure, text, interactive elements, content (e.g. contrast, OCR comparison of the extractable "
              "text); veraPDF results mapped to requirements; score = passed / (passed + failed)"]),
            ("36 semantic rules", "G", True,
             ["Only with a model. Judge DeepSeek-V4-Flash via uniGPT, `eval-template-1.1`, temperature 0, rubric "
              "0–4; depth quick = 1 run (deep = adaptive repeats, only on request); content fenced; skipped when a "
              "cap fixes Q; GenAI never overrides a deterministic fail"]),
            ("Aggregate", "D", False,
             ["T, S = weighted means (core 3, supplemental 1); Q = 0.5 T + 0.5 S; N/A and inconclusive excluded "
              "(coverage reported); failing D rule of a blocker (PER-06, PER-19) or integrity failure → Q ≤ 0.40; "
              "a critical S item → requirement not met"]),
        ], "`<name>.report.json` / `.html`: T, S, Q, coverage, status `baseline_not_met` | `baseline_incomplete` | "
           "`baseline_met_with_findings` | `baseline_met` | `baseline_met_plus`"),
    ]
    bottoms = []
    for (title, sub, cards, result), lx in zip(lanes, xs):
        yy = y
        hh = 30 + para(None, 0, 0, [sub], LW - 24, 12.5, draw=False) + 10
        f.add(f'<rect x="{lx}" y="{yy:.1f}" width="{LW}" height="{hh:.1f}" rx="8" fill="{PANEL}" stroke="{INK}" '
              f'stroke-width="1.4"/>', yy + hh)
        f.add(tline(lx + 12, yy + 23, words(title), 15.5, INK, bold=True))
        para(f, lx + 12, yy + 31, [sub], LW - 24, 12.5, color=MUTED)
        yy += hh
        for i, (t, c, opt, b) in enumerate(cards, 1):
            yy = vgap(f, lx + 25, yy, 16)
            yy += card(f, lx, yy, LW, i, t, c, b, opt=opt, size=13.5, tsize=15)
        yy = vgap(f, lx + 25, yy, 16)
        rh = panel(None, 0, 0, LW, None, [result], size=13.5, draw=False)
        panel(f, lx, yy, LW, None, [result], size=13.5, fill=RESULT_FILL, stroke=INK)
        bottoms.append(yy + rh)
    y = max(bottoms) + 14
    y += para(f, 40, y, ["A method that cannot run yields `not_run` or `inconclusive`, never `pass`. veraPDF "
                         "compliance covers the machine-checkable rules only."], 920, 13, color=MUTED, italic=True)
    y += 4
    for lx in xs:
        arrow(f, [(lx + LW / 2, y), (lx + LW / 2, y + 22)])
    y += 24
    y += iobar(f, 40, y, 920, "RESULT", "Evidence about the output PDF",
               ["• internal report: feedback inside every run (part of the run directory)",
                "• pdfeval report: independent scores for the thesis comparison; a status of the framework, not a "
                "certification"])
    legend(f, decision=False)
    return f


# --------------------------------------------------------------------------------------
# Figure 08: routing
# --------------------------------------------------------------------------------------

def route_box(f, x, y, w, name, cls, desc):
    col = CLS[cls][0]
    hh = 22 + para(None, 0, 0, [desc], w - 30, 13, draw=False) + 22
    f.add(f'<rect x="{x}" y="{y:.1f}" width="{w}" height="{hh:.1f}" rx="8" fill="{CLS[cls][1]}" stroke="{col}" '
          f'stroke-width="1.8"/>', y + hh)
    f.add(tline(x + 14, y + 24, words(f"**{name}**"), 16, INK))
    para(f, x + 14, y + 32, [desc], w - 28, 13, color=INK)
    return hh


def fig08():
    f = Fig("08_routing")
    header(f, "R", "Automatic Routing (pipeline auto)",
           "`pipeline/router.py::select_route` · runs once after the layout step of the auto prelude · "
           "first matching rule wins")
    y = 108
    pre = [("parse", "D", False, 150), ("text_recovery", "L", True, 214), ("layout", "DH", False, 150),
           ("document_features", "H", False, 262)]
    x = 40
    hmax = 0
    for i, (n, c, opt, w) in enumerate(pre):
        sub = {"text_recovery": "when: needs_ocr", "document_features": "measured on the prelude IR"}.get(n, "")
        h = chip(f, x, y, w, [f"`{n}`"] + ([sub] if sub else []), c, opt=opt, h=56)
        hmax = max(hmax, h)
        if i < len(pre) - 1:
            arrow(f, [(x + w + 2, y + 28), (x + w + 30, y + 28)])
        x += w + 32
    y += hmax + 14
    feats = ["• `text_chars`: visible + invisible characters  • `existing_tags_usable`: `tagging.usable` (figure 1)",
             "• `uncaptioned_figures` = images covering > 1 % of a page − caption-like strings (“Abbildung 3”, “Fig. 2”)",
             "• `formula_candidates` = characters in math fonts  • `scanned_pages`, `ocr_pages`",
             "• `llm_available`, `vlm_available`: provider configured, and local or consent `PDFA11Y_ALLOW_EXTERNAL_AI`",
             "• `complexity` is still computed and stored, but no longer used for routing"]
    y += panel(f, 40, y, 920, "Document features (`router.document_features`)", feats, size=13.5)
    DX, DW, DH = 236, 340, 96
    OX, OW = 640, 320
    y += 24

    def rule(y0, lines, yes_name, yes_cls, yes_desc, label="yes"):
        cy = y0 + DH / 2
        diamond(f, DX, cy, DW, DH, lines, 14)
        bh = route_box(f, OX, cy - 36, OW, yes_name, yes_cls, yes_desc)
        arrow(f, [(DX + DW / 2, cy), (OX - 2, cy)])
        tag(f, DX + DW / 2 + 12, cy - 8, label, 13)
        return y0 + max(DH, (cy - 36 - y0) + bh)

    arrow(f, [(DX, y - 24), (DX, y - 1)])
    b = rule(y, ["**R0** · no text even", "after OCR?"], "baseline", "H", "deterministic path; tags graphics only")
    y = vgap(f, DX, y + DH, 30)
    tag(f, DX + 8, y - 10, "no", 13)
    b = rule(y, ["**R1** · existing tags", "usable?"], "preserve", "D", "keep and improve the existing tree")
    y = vgap(f, DX, y + DH, 30)
    tag(f, DX + 8, y - 10, "no", 13)
    # R2 with the availability check
    cy = y + DH / 2
    diamond(f, DX, cy, DW, DH, ["**R2** · uncaptioned figures ≥ 1", "or math-font characters ≥ 20?"], 13.5)
    d2x = 560
    arrow(f, [(DX + DW / 2, cy), (d2x - 115, cy)])
    tag(f, DX + DW / 2 + 12, cy - 8, "yes", 13)
    diamond(f, d2x + 8, cy, 230, 84, ["LLM **and** VLM", "available?"], 13.5)
    hx = d2x + 8 + 115 + 30
    hb = route_box(f, hx, cy - 34, 960 - hx, "hybrid", "G", "rules + LLM, VLM formulas and alt text")
    arrow(f, [(d2x + 8 + 115, cy), (hx - 2, cy)])
    tag(f, d2x + 8 + 115 + 4, cy - 8, "yes", 12.5)
    r2b_y = cy + 42 + 26
    arrow(f, [(d2x + 8, cy + 42), (d2x + 8, r2b_y - 1)])
    tag(f, d2x + 16, cy + 60, "no", 12.5)
    bb = route_box(f, 448, r2b_y, 512, "baseline (R2b)", "H",
                   "the benefit exists, but no provider or no consent; recorded as fallback from hybrid")
    y = max(y + DH, r2b_y + bb) + 10
    arrow(f, [(DX, cy + DH / 2), (DX, y + 20 - 1)])
    tag(f, DX + 8, y + 4, "no", 13)
    y += 20
    b = rule(y, ["**R2c** · captions or large images,", "no scan, VLM available?"], "figures", "G",
             "baseline + VLM alt text and long descriptions (D56)")
    y = vgap(f, DX, y + DH, 30)
    tag(f, DX + 8, y - 10, "no", 13)
    b = rule(y, ["**R3** · scanned or", "OCR pages?"], "baseline_title / baseline", "H",
             "deterministic structure on the OCR text layer; GenAI title step if an LLM is available (D66)")
    y = vgap(f, DX, y + DH, 30)
    tag(f, DX + 8, y - 10, "no", 13)
    h = route_box(f, DX - 170, y, 340, "R4 · baseline_title / baseline", "H",
                  "default: born-digital, no figures or no VLM; GenAI title if an LLM is available (D66)")
    y += h + 26
    arrow(f, [(DX, y - 26), (DX, y - 1)])
    y += iobar(f, 40, y, 920, "RESULT", "Selected pipeline continues on the prelude IR",
               ["• the steps of the chosen pipeline after `layout` (structure → enrich → write → validate) are appended",
                "• Decision `route` (rule, reason, features, fallback flag) in the IR; `execution_report.json` records "
                "requested and selected pipeline, rule and reason",
                "• thresholds from `auto.yaml`: `uncaptioned_figures_min: 1`, `formula_chars_min: 20`, "
                "`prefer_genai: true`, `captioned_figures_genai: true`, `title_genai: true`"])
    legend(f, optional=True)
    return f


# --------------------------------------------------------------------------------------
# Figure 09: GenAI integration
# --------------------------------------------------------------------------------------

def fig09():
    f = Fig("09_genai_integration")
    header(f, "G", "GenAI Integration: from proposal to IR change",
           "`adapters/ai/gateway.py::AIGateway.call` and the GenAI adapters · applies to every LLM / VLM call")
    y = 108
    ads = [("`llm_refine`", "role llm · refine-1.0", "stage 3"),
           ("`genai_tables`", "role llm · tables-1.0", "stage 3, hybrid"),
           ("`formula_recognition`", "role vlm · formula-1.0", "stage 4, hybrid"),
           ("`genai_alt_text`", "role vlm · alt-1.1", "stage 4"),
           ("`genai_long_description`", "role vlm · longdesc-1.2", "stage 4"),
           ("`vlm_page_structure`", "role vlm · page-1.2", "stage 3, image_first")]
    per_row = 3
    cw = (920 - (per_row - 1) * 10) / per_row
    for i, (a, b, c) in enumerate(ads):
        chip(f, 40 + (i % per_row) * (cw + 10), y + (i // per_row) * 80, cw, [a, b, c], "G", size=12.5, h=70)
    y += ((len(ads) + per_row - 1) // per_row) * 80 - 4
    y += para(f, 40, y, ["GenAI adapters (prompt versions from `prompts.py`); GenAI adapters are never cached "
                         "(`deterministic = False`)."], 920, 12.5, color=MUTED, italic=True)
    X, W = 40, 580
    y += 12
    arrow(f, [(X + 25, y - 6), (X + 25, y + 19)])
    y += 20
    top = y
    gi, gy = f.mark(), y
    y += 36
    steps = [
        ("Build the request (adapter)", "D",
         ["System prompt, document content fenced in `<document_content>` as untrusted data, JSON schema, optional "
          "images (page render, crop); prompt version and hash."]),
        ("Resolve the role to a provider", "D",
         ["Roles `llm` and `vlm`, each configured separately (provider, model)."]),
        ("Check consent", "D",
         ["Remote provider without `PDFA11Y_ALLOW_EXTERNAL_AI=true` → `AIUnavailable`."]),
        ("Check the budget", "D",
         ["Spend ≥ `PDFA11Y_MAX_CREDITS` or `PDFA11Y_MAX_COST_USD` → `AIBudgetExceeded`."]),
        ("Call the model", "G", ["`generate_json` on the provider."]),
        ("Validate against the schema", "D",
         ["Pydantic model; on violation one retry with the error message; a second failure → `AIOutputInvalid`."]),
        ("Write the ledger entry", "D",
         ["Role, provider, model, prompt version, prompt and content hash, tokens, cost, latency, status; no "
          "document text → `ai_calls.json`."]),
    ]
    for i, (t, c, b) in enumerate(steps, 1):
        if i > 1:
            y = vgap(f, X + 43, y, 14)
        y += card(f, X + 18, y, W - 36, i, t, c, b, size=14)
    y += 14
    group(f, gi, X, gy, W, y - gy, "AIGateway.call", "DG")
    left_bottom = y
    RX, RW = 644, 316
    ry = top
    models = ["• remediation: `gemma-4-31B-it` via uniGPT (roles llm, vlm)",
              "• evaluation in pdfeval: `DeepSeek-V4-Flash` via uniGPT, so the judge differs from the generating model",
              "• image_first experiment only (2026-11-08): `claude-opus-5-5`, `gpt-5.5`, `gemini-3.5-flash`",
              "• providers in the code: uniGPT, Anthropic, OpenAI, Gemini, Ollama, LiteLLM"]
    ry += panel(f, RX, ry, RW, "Models in this project", models) + 14
    errs = ["• `AIUnavailable`, `AIBudgetExceeded`, `AIOutputInvalid` reach the adapter",
            "• the adapter keeps the previous result (e.g. `llm.refine.chunk_failed`) or the step fails",
            "• a failed optional step is rolled back by the engine; required step without provider → run "
            "`unavailable`"]
    ry += panel(f, RX, ry, RW, "On errors", errs)
    y = max(left_bottom, ry) + 26
    arrow(f, [(X + 25, left_bottom + 1), (X + 25, y - 1)])
    h = card(f, X, y, 920, 8, "Ground and threshold the proposal (adapter)", "D",
             ["IDs must exist in the IR (unknown IDs are ignored); confidence thresholds, e.g. role ≥ 0.7, page order "
              "≥ 0.7 and a full permutation, alt text ≥ 0.5, decorative ≥ 0.85."])
    y += h
    cy = y + 30 + 40
    arrow(f, [(300, y + 1), (300, cy - 40 - 1)])
    diamond(f, 300, cy, 220, 80, ["accepted?"], 14.5)
    arrow(f, [(410, cy), (560, cy)])
    tag(f, 420, cy - 8, "yes", 12.5)
    c1 = chip(f, 562, cy - 32, 398, ["apply to the IR", "Provenance: adapter, model, prompt version"], "D",
              fill=RESULT_FILL, h=64)
    yy = cy + 40 + 26
    arrow(f, [(300, cy + 40), (300, yy - 1)])
    tag(f, 308, cy + 58, "no", 12.5)
    c2 = chip(f, 40, yy, 520, ["keep the previous result", "Decision or Evidence records the rejection and its reason"],
              "D", h=64)
    y = yy + 64 + 26
    arrow(f, [(761, cy + 32), (761, y - 1)])
    arrow(f, [(300, yy + 64), (300, y - 1)])
    y += iobar(f, 40, y, 920, "RESULT", "Traceable IR change, or a recorded rejection",
               ["• GenAI output is never written directly: schema, grounding and thresholds come first",
                "• every call is in `ai_calls.json`; totals (calls, tokens, credits, cost) in the run metrics"])
    legend(f)
    return f


# --------------------------------------------------------------------------------------
# helpers for the thesis-chapter figures (10-14)
# --------------------------------------------------------------------------------------

def cell(f, x, y, w, h, title, lines=(), size=12.5, tsize=13.5, fill="#FFFFFF", stroke=RULE2, plan=None,
         dashed=False, bar=None):
    """Box with a fixed height, a bold title and wrapped lines; `plan` adds a muted 'plan:' line."""
    dash = ' stroke-dasharray="6 4"' if dashed else ""
    f.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="7" fill="{fill}" stroke="{stroke}" '
          f'stroke-width="1.4"{dash}/>', y + h)
    left = 10
    if bar:
        f.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="6" height="{h:.1f}" rx="3" fill="{bar}"/>')
        left = 15
    yy = y + 8
    yy += para(f, x + left, yy, [title], w - left - 8, tsize, bold=True) + 1
    if lines:
        yy += para(f, x + left, yy, list(lines), w - left - 8, size)
    if plan:
        para(f, x + left, yy + 2, [plan], w - left - 8, size - 1, color=MUTED, italic=True)


def cell_h(w, title, lines=(), size=12.5, tsize=13.5, plan=None, bar=None):
    left = 15 if bar else 10
    h = 8 + para(None, 0, 0, [title], w - left - 8, tsize, bold=True, draw=False) + 1
    if lines:
        h += para(None, 0, 0, list(lines), w - left - 8, size, draw=False)
    if plan:
        h += 2 + para(None, 0, 0, [plan], w - left - 8, size - 1, draw=False)
    return h + 6


# --------------------------------------------------------------------------------------
# Figure 10: deployment (D41)
# --------------------------------------------------------------------------------------

def fig10():
    f = Fig("10_deployment")
    header(f, None, "Deployment: two ways to the same API",
           "Shared API on the university VM (native installation) and a local Docker container (D41); same code, "
           "same lock files, same REST calls")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "Client: curl, scripts, a browser (OpenAPI docs at /docs) or the CLI",
               ["Identical calls in both ways: `POST /jobs/remediate`, `GET /runs/{id}`, "
                "`GET /runs/{id}/artifacts/output_pdf`. Only the address and the key differ."])
    LW, XA, XB = 448, 40, 512
    gtop = y + 52
    arrow(f, [(XA + LW / 2, y + 1), (XA + LW / 2, gtop - 1)], "HTTPS · university network or VPN · `X-API-Key`",
          (XA + LW / 2 + 8, y + 30))
    arrow(f, [(XB + LW / 2, y + 1), (XB + LW / 2, gtop - 1)], "`http://127.0.0.1:8000` · no key",
          (XB + LW / 2 + 8, y + 30))
    A = [("Caddy 2.6.2 (HTTPS reverse proxy)",
          ["internal certificate authority while the VM is reachable only from the university network"], False),
         ("`pdfa11y-api` (systemd service)",
          ["• `pdfa11y serve` on 127.0.0.1:8000 with the embedded worker; one run at a time, 1800 s per run",
           "• API keys required; GenAI only for keys with `allow-ai`; runs per day and pages per document limited"],
          False),
         ("Native uv environments",
          ["• `/opt/pdfa11y/app/.venv` from `uv.lock` (pdfeval environment prepared for D40)",
           "• updated with `deploy/server/update.sh` (rsync allowlist, `uv sync --frozen`)"], False),
         ("System tools (Ubuntu 24.04 packages)",
          ["veraPDF 1.30.3 · Java 21 · Tesseract 5 (deu, eng) · libgl1 · isolated RapidOCR environment (ONNX) and "
           "PaddleOCR environment without oneDNN (R-24)"], False),
         ("LiteLLM 1.105.3 + PostgreSQL 16.4 (Docker, 127.0.0.1:4000)",
          ["shared uniGPT key in a root-only file; virtual key with 10 credits per 30 days (D27)"], False),
         ("Data", ["`/var/lib/pdfa11y` on a 100 GB volume: SQLite database, storage, caches; runs older than 7 days "
                   "are deleted"], False)]
    B = [("Docker host",
          ["Linux: Docker Engine · macOS: Docker Desktop (amd64 emulated on Apple Silicon) · Windows: Docker inside "
           "WSL 2 (not tested)"], False),
         ("Container `pdfa11y:local`",
          ["• `ubuntu:24.04`, platform `linux/amd64`, unprivileged user `pdfa11y` (uid 10001)",
           "• `pdfa11y serve` bound to 127.0.0.1:8000; authentication off; embedded worker, one run at a time"],
          False),
         ("Project uv environments",
          ["• `/opt/pdfa11y/app/.venv` and `pdfeval/.venv`, built with `uv sync --frozen` from the lock files",
           "• deterministic pdfeval after every run (D40)"], False),
         ("System tools (Ubuntu 24.04 packages)",
          ["veraPDF 1.30.3 (GPG signature verified) · OpenJDK 21 · Tesseract 5 (deu, eng) · libgl1 · RapidOCR and "
           "PaddleOCR environments built on first use"], False),
         ("Optional `.env` (read at start, never copied into the image)",
          ["the user's own uniGPT or provider key and consent; without it GenAI is off"], True),
         ("Data", ["volume `pdfa11y-data` → `/data` (database, storage, models); folder `./work` → `/work` for CLI "
                   "batches"], False)]
    ga, gb = f.mark(), None
    yy = gtop + 38
    rows = []
    for (ta, la, oa), (tb, lb, ob) in zip(A, B):
        h = max(cell_h(LW - 24, ta, la, size=12.5), cell_h(LW - 24, tb, lb, size=12.5))
        rows.append((yy, h))
        cell(f, XA + 12, yy, LW - 24, h, ta, la, dashed=oa)
        cell(f, XB + 12, yy, LW - 24, h, tb, lb, dashed=ob)
        yy += h + 10
    gbot = yy + 4
    group(f, ga, XA, gtop, LW, gbot - gtop, "A  University VM · OpenStack, 8 vCPU, 16 GB, x86-64")
    group(f, ga, XB, gtop, LW, gbot - gtop, "B  Local container · the user's own computer")
    y = gbot + 34
    uh = cell_h(520, "uniGPT (University of Münster, OpenAI-compatible)",
                ["`gemma-4-31B-it` for remediation (roles llm, vlm); `DeepSeek-V4-Flash` as pdfeval judge"])
    ux = 240
    arrow(f, [(XA + LW / 2, gbot + 1), (XA + LW / 2, y - 1)], "via LiteLLM (budgeted key)",
          (XA + LW / 2 + 8, gbot + 22))
    arrow(f, [(XB + LW / 2, gbot + 1), (XB + LW / 2, y - 1)], "only with the user's own key in `.env`",
          (XB + LW / 2 + 8, gbot + 22), dashed=True)
    cell(f, ux, y, 520, uh, "uniGPT (University of Münster, OpenAI-compatible)",
         ["`gemma-4-31B-it` for remediation (roles llm, vlm); `DeepSeek-V4-Flash` as pdfeval judge"],
         fill=CLS["G"][1], stroke=CLS["G"][0])
    y += uh + 24
    hh = panel(f, 40, y, 920, "Shared by both ways and by the development machine",
               ["• one code base (`src/pdfa11y`, `pdfeval/`), the same `uv.lock` files and the same Ubuntu 24.04 tool "
                "versions on x86-64, so results can be compared across the VM and the container",
                "• development and tests: macOS (Apple Silicon), Python 3.12 in a uv-managed `.venv`, Visual Studio "
                "Code, Git with a GitHub remote, `pytest`"])
    f.maxy = max(f.maxy, y + hh)
    return f


# --------------------------------------------------------------------------------------
# Figure 11: layered architecture as implemented (with the planned components)
# --------------------------------------------------------------------------------------

def fig11():
    f = Fig("11_architecture_layers")
    header(f, None, "Layered architecture of pdfa11y as implemented",
           "The five layers of the initial design plus infrastructure; muted lines name the planned component "
           "where the implementation differs")
    LX, LWD, CX = 40, 170, 222
    CWALL = 960 - CX - 12
    layers = [
        ("Entry layer", INK, [
            ("REST API", ["FastAPI, 21 routes, OpenAPI document; uploads, jobs, runs, artifacts"], None),
            ("Command line", ["Typer: process, batch, compare, rerun, evaluate, keys, serve, …"],
             "plan: FastAPI only; CLI and MCP as later options (MCP not built)"),
            ("Access control", ["API keys (SHA-256), grants with per-key file names, quotas, rate limit; users' own AI keys (D27, D70)"], None)]),
        ("Application layer", INK, [
            ("Service", ["ingest (SHA-256, read-only copy), jobs, runs, manifests, execution report"], None),
            ("Reruns", ["from any stage on the IR snapshot, optionally with edited roles, alt text, language"],
             "plan: review decisions as a separate use case"),
            ("Comparison", ["one document × several pipelines × repeats; experiment matrix"], None)]),
        ("Pipeline and orchestration", INK, [
            ("Pipeline YAML", ["declarative steps per stage, validated with Pydantic and the registry"],
             "plan: one base configuration with derived variants"),
            ("Engine", ["conditions, capability check, fallbacks, cache, IR validation, snapshots, rollback"], None),
            ("Router (auto)", ["rules R0–R4 on document features select preserve, hybrid, figures, baseline_title or baseline"], None)]),
        ("Ports", INK, [
            ("StageAdapter", ["one interface for all technologies; seven stages from parse to validate"], None),
            ("Intermediate Representation", ["DocumentIR 1.3.0: typed, versioned, validated between stages"],
             "plan: separate IR service")]),
        ("Adapters", INK, [
            ("PDF libraries", ["pikepdf, pdfminer.six, pdfplumber, pypdfium2"],
             "plan also: PyMuPDF, Tika, iText (not used)"),
            ("Models and tools", ["RapidOCR, PaddleOCR, Tesseract, PP-DocLayout, PP-FormulaNet, TableFormer "
                                  "(Docling), lingua, OpenDataLoader (isolated)"],
             "plan also: Donut, Nougat, iTagPDF, PAVE (not integrated)"),
            ("AI gateway", ["uniGPT, Anthropic, OpenAI, Gemini, Ollama, LiteLLM"],
             "plan: every call through LiteLLM; now optional"),
            ("Validation", ["own structural checker, veraPDF, pdfeval hook"], None)]),
        ("Infrastructure", MUTED, [
            ("Database", ["SQLite via SQLAlchemy; PostgreSQL URL supported, untested"],
             "plan: PostgreSQL + Alembic"),
            ("Job queue", ["database-backed queue; one spawned process per run with a hard timeout"],
             "plan: batch manager with Redis (Celery)"),
            ("Storage", ["local, content-addressed; S3 interface only"], "plan: MinIO"),
            ("Operation", ["systemd + Caddy on the VM; Docker Compose locally (D41)"], None)]),
    ]
    y = 108
    for name, col, cells in layers:
        n = len(cells)
        cw = (CWALL - (n - 1) * 10) / n
        h = max(cell_h(cw, t, ls, plan=pl) for t, ls, pl in cells) + 16
        f.add(f'<rect x="{LX}" y="{y:.1f}" width="{960 - LX}" height="{h:.1f}" rx="9" fill="{PANEL}" '
              f'stroke="{RULE}" stroke-width="1"/>', y + h)
        f.add(f'<rect x="{LX}" y="{y:.1f}" width="6" height="{h:.1f}" rx="3" fill="{col}"/>')
        para(f, LX + 18, y + h / 2 - 10, [name], LWD - 22, 15, bold=True)
        for i, (t, ls, pl) in enumerate(cells):
            cell(f, CX + i * (cw + 10), y + 8, cw, h - 16, t, ls, plan=pl)
        y += h
        if name != "Infrastructure":
            arrow(f, [(LX + 90, y + 1), (LX + 90, y + 15)])
            y += 16
    y += 18
    hh = panel(f, 40, y, 920, "Separate package: pdfeval",
               ["Independent evaluation framework with its own project, lock file and CLI; it imports nothing from "
                "pdfa11y. pdfa11y starts its deterministic part as a separate program after every run (D40)."])
    f.maxy = max(f.maxy, y + hh)
    return f


# --------------------------------------------------------------------------------------
# Figure 12: Intermediate Representation
# --------------------------------------------------------------------------------------

def fig12():
    f = Fig("12_intermediate_representation")
    header(f, None, "Intermediate Representation (DocumentIR 1.3.0)",
           "`ir/models.py`: one JSON document per run that every stage reads and extends; validated after layout, "
           "structure and enrich")
    y = 106
    top = y
    LX, LW = 40, 290
    doc = [("`source`", "file name, SHA-256, PDF version, pages, encryption, producer, working-PDF hash"),
           ("`metadata`", "title (+ source), language (+ source, confidence), XMP, `pdfuaid`, DisplayDocTitle, outlines"),
           ("`tagging`", "existing tree: counts, roles, RoleMap, ParentTree consistency, **usable** flag, problems"),
           ("`fonts` · `profile`", "fonts (embedded, ToUnicode); born-digital / scanned / mixed, complexity"),
           ("`issues[]`", "code, severity, stage, page, element, requirement IDs"),
           ("`decisions[]`", "routing, fallbacks, accepted and rejected AI proposals, conditions"),
           ("`history[]`", "per stage: adapter, version, parameter hash, duration, counts, cache hit")]
    gi = f.mark()
    yy = y + 38
    for t, d in doc:
        h = cell_h(LW - 24, t, [d], size=12.5)
        cell(f, LX + 12, yy, LW - 24, h, t, [d], size=12.5)
        yy += h + 8
    group(f, gi, LX, y, LW, yy - y + 4, "Document level")
    left_bottom = yy + 4
    MX, MW = 350, 280
    gi = f.mark()
    yy = y + 38
    prim = [("`pages[]`", "size, rotation, boxes, operator count and **content digest**"),
            ("`TextSpan`", "word: page, `op_index`, `char_start`/`char_end`, text, bbox, font, size, bold/italic, "
                           "`existing_mcid`, `invisible`, `unicode_ok`, colour"),
            ("`GraphicObject`", "image, path, shading or form with `op_start`..`op_end`"),
            ("`Annotation`", "subtype, rect, `annot_index`, URI or destination, `dest_resolves` (1.3.0)"),
            ("lines · regions", "lines from spans; XY-cut regions as the base reading order")]
    for t, d in prim:
        h = cell_h(MW - 24, t, [d], size=12.5)
        cell(f, MX + 12, yy, MW - 24, h, t, [d], size=12.5)
        yy += h + 8
    group(f, gi, MX, y, MW, yy - y + 4, "Grounded primitives (stage 2)")
    mid_bottom = yy + 4
    RX, RW = 680, 280
    gi = f.mark()
    yy = y + 38
    el = [("`elements{}` + `root_id`", "the proposed logical structure: flat table with parent and children IDs"),
          ("`Element`", "role (standard type or `Artifact`), `content` = ContentRefs to primitives, reading order, "
                        "alt, actual text, lang, heading level, list and table-cell attributes, confidence, "
                        "`needs_review`"),
          ("`provenance[]` · `evidence[]`", "stage, adapter, method, model, prompt hash; why the role was assigned"),
          ("`original_elements{}`", "the pre-existing tree, grounded to spans via MCIDs (used by preserve)")]
    for t, d in el:
        h = cell_h(RW - 24, t, [d], size=12.5)
        cell(f, RX + 12, yy, RW - 24, h, t, [d], size=12.5)
        yy += h + 8
    group(f, gi, RX, y, RW, yy - y + 4, "Logical structure (stages 3–4)")
    right_bottom = yy + 4
    arrow(f, [(RX + 10, y + 175), (MX + MW - 10, y + 175)], None)
    y = max(left_bottom, mid_bottom, right_bottom) + 22
    hh = panel(f, 40, y, 920, "Invariants checked by `ir/validation.py`",
               ["• unique IDs; valid pages and boxes; non-empty glyph ranges; `op_index` within the operator count",
                "• parent and child links consistent, tree acyclic and reachable from the root",
                "• every content reference resolves on the right page, and every primitive has **exactly one** owner",
                "• unique reading-order indices; table cells inside the table shape; header and caption references exist",
                "• deterministic JSON (sorted keys); loading migrates older schema versions or rejects unknown ones; "
                "a snapshot after every stage enables reruns"])
    f.maxy = max(f.maxy, y + hh)
    return f


# --------------------------------------------------------------------------------------
# Figure 13: pdfeval evaluation process
# --------------------------------------------------------------------------------------

def fig13():
    f = Fig("13_pdfeval_process")
    header(f, None, "pdfeval: evaluation process",
           "`pdfeval/src/pdfeval/runner.py::evaluate` · independent of pdfa11y · catalogue 2.2.0, scoring "
           "configuration 1.6.0")
    y = 106
    y += iobar(f, 40, y, 920, "INPUT", "PDF to evaluate (+ optional original for the integrity check)",
               ["Any PDF, remediated or not. Options: model and provider for the semantic rules, depth "
                "quick | deep | full, PDF/UA standard (auto by PDF version)."])
    X, W = 40, 600
    y += 22
    steps = [
        ("Load catalogue and scoring configuration", "D", False,
         ["43 requirements (28 core, 15 supplemental, tiers as in WCAG 3), 116 versioned rules in ACT style, "
          "veraPDF rule mapping, "
          "weights, thresholds and caps; the loader rejects an inconsistent catalogue"]),
        ("Extract document facts", "D", False,
         ["pikepdf: structure tree, RoleMap, ParentTree, annotations, forms, metadata · pdfminer.six: glyphs with "
          "MCID, artifact status, colour, render mode · pypdfium2: page renders"]),
        ("Run veraPDF", "D", True,
         ["profile by PDF version: ua1 for PDF 1.x (ua2 informative), ua2 for PDF 2.0 (wt1a, wt1r informative); "
          "every validator rule is mapped to a requirement or listed as unmapped"]),
        ("Deterministic rules", "DH", False,
         ["62 checks on the PDF objects and 18 veraPDF rules; each finding is pass, fail, not applicable or "
          "inconclusive with page, object and evidence; a check that cannot run is inconclusive, never pass"]),
        ("Integrity check", "D", True,
         ["only with the original: rendered pixels (per channel ≤ 24, ≤ 0.2 % of a page) and the multiset of "
          "visible words; added invisible OCR text is counted separately"]),
    ]
    for i, (t, c, opt, b) in enumerate(steps, 1):
        if i > 1:
            y = vgap(f, X + 25, y, 14)
        y += card(f, X, y, W, i, t, c, b, opt=opt, size=13.5, tsize=15)
    cy = y + 22 + 44
    arrow(f, [(X + W / 2, y + 1), (X + W / 2, cy - 44 - 1)])
    diamond(f, X + W / 2, cy, 400, 88, ["Does a cap already fix Q?", "(blocker or integrity fail and α·T ≥ cap)"], 13)
    y = cy + 44 + 20
    arrow(f, [(X + W / 2, cy + 44), (X + W / 2, y - 1)])
    tag(f, X + W / 2 + 8, cy + 60, "no", 12.5)
    y += card(f, X, y, W, 6, "Semantic rules (GenAI)", "G",
              ["36 rules with a rubric 0–4; reproducible sample of items (seed, ≤ 3 per rule in quick); a builder "
               "sends only the needed data (crop, context, tag, linearised order); content fenced in `<pdf_data>`; "
               "deterministic prefilter for placeholders and injection patterns; JSON answer, cache, cost ledger; "
               "deep repeats only borderline items; a truncated answer is retried with twice the tokens"],
              opt=True, size=13.5, tsize=15)
    y = vgap(f, X + 25, y, 14)
    ah = card(f, X, y, W, 7, "Aggregate scores and status", "D",
              ["rule → requirement → T, S, Q, coverage, conformance status"], size=13.5, tsize=15)
    arrow(f, [(X + W / 2 + 200, cy), (X + W + 12, cy), (X + W + 12, y + ah / 2), (X + W + 2, y + ah / 2)],
          "yes: skip GenAI", (X + W / 2 + 212, cy - 8))
    y += ah
    left_bottom = y
    RX, RW = 664, 296
    ry = 106 + 96
    ry += panel(f, RX, ry, RW, "Rule types (116)",
                ["• **D** 62 deterministic rules on PDF objects", "• **V** 18 rules that read veraPDF results",
                 "• **S** 36 semantic rules, rubric 0–4", "• H-type requirements have at least one D and one S rule"]) + 14
    ry += panel(f, RX, ry, RW, "Judge and providers",
                ["• uniGPT, Anthropic, Ollama, LiteLLM; remote only with `--allow-external`",
                 "• project default: DeepSeek-V4-Flash, i.e. not the remediation model",
                 "• GenAI never overrides a deterministic fail", "• without a model: S rules inconclusive, S and Q "
                 "not computed"]) + 14
    ry += panel(f, RX, ry, RW, "Called from pdfa11y (D40)",
                ["• after every run as a separate program: deterministic part only, `PDFEVAL_*` variables removed",
                 "• result in the run metrics and as `pdfeval_report.json` / `.html`"])
    y = max(left_bottom, ry) + 22
    arrow(f, [(X + 25, left_bottom + 1), (X + 25, y - 1)])
    y += iobar(f, 40, y, 920, "RESULT", "`<name>.report.json` (versioned schema) and an accessible `<name>.report.html`",
               ["T, S, Q with coverage and the basis of S; per requirement a judgement met / minor / not met "
                "(ADR-0014) down to each finding (rule, page, object, evidence, method, hint); per failed rule an "
                "evidence class confirmed / plausible risk / unverified (ADR-0013); versions, configuration, sample "
                "and cost"])
    legend(f, cls="DHG", optional=True, decision=True)
    return f


# --------------------------------------------------------------------------------------
# Figure 14: pdfeval scoring
# --------------------------------------------------------------------------------------

def fig14():
    f = Fig("14_pdfeval_scoring")
    header(f, None, "pdfeval: scoring system",
           "`pdfeval/src/pdfeval/scoring.py` with `catalog/scoring.yaml` 1.6.0 · from single findings to the "
           "document scores and the conformance status")
    X, W = 40, 560
    y = 112
    lv = [
        ("Finding", "one check instance on one object: **pass**, **fail**, **not applicable** or **inconclusive**",
         None),
        ("Rule score", "D rule: passed / (passed + failed) · S rule: mean of the item medians / 4 (rubric 0–4); "
                       "an S rule passes at ≥ 0.75; one item at or below its critical level fails the rule "
                       "(PER-19-S1: level 1, ADR-0025)", None),
        ("Requirement", "t_r = mean of its D rules · s_r = mean of its S rules; judgement met / minor / not met by the "
                        "worst rule (ADR-0014); a deterministic fail is never overridden; tested only if all "
                        "applicable rules are conclusive; open candidates of a D rule resolved by its S rule do not "
                        "count (ADR-0026)", None),
        ("Document scores", "**T** = Σ w·t_r / Σ w · **S** = Σ w·s_r / Σ w, weights core 3, supplemental 1; not "
                            "applicable and inconclusive results are left out and lower the coverage", None),
        ("Quality score", "**Q** = α·T + (1 − α)·S with α = 0.5", None),
    ]
    for i, (t, d, _) in enumerate(lv, 1):
        if i > 1:
            y = vgap(f, X + 25, y, 16)
        y += card(f, X, y, W, i, t, "D", [d], size=13.5, tsize=15)
    y = vgap(f, X + 25, y, 16)
    y += card(f, X, y, W, 6, "Caps and qualifiers on Q", "D",
              ["• a failing D rule of a blocker requirement (PER-06 structure tree, PER-19 text representation) or "
               "`integrity_failed` caps Q at 0.40",
               "• core coverage < 0.8 → Q `provisional`; without T or S → `not_computable`; S skipped because of a "
               "cap → `capped`"], size=13.5, tsize=15)
    left_bottom = y
    RX, RW = 640, 320
    ry = 112
    f.add(tline(RX, ry + 14, words("Conformance status (first match)"), 15, INK, bold=True))
    ry += 30
    st = [("`integrity_failed`", "headline status when the integrity check fails"),
          ("`baseline_not_met`", "a core requirement is not met (worst rule: D < 0.80, S < 0.50, a critical item, "
                                 "or a failing D rule of a blocker)"),
          ("`baseline_incomplete`", "an applicable core rule is inconclusive"),
          ("`baseline_met_with_findings`", "minor findings only (D 0.80–0.95, S 0.50–0.75); D ≥ 0.95 is tolerated"),
          ("`baseline_met_plus`", "all core requirements met and every supplemental rule passes or is not applicable"),
          ("`baseline_met`", "otherwise")]
    for i, (t, d) in enumerate(st):
        h = cell_h(RW, t, [d], size=12.5)
        cell(f, RX, ry, RW, h, t, [d], size=12.5, fill=RESULT_FILL if i == len(st) - 1 else "#FFFFFF")
        ry += h
        if i < len(st) - 1:
            ry = vgap(f, RX + 30, ry, 14)
    ry += 14
    ry += panel(f, RX, ry, RW, "Reading the scores",
                ["• Q is compensatory; the main results are T, S with its basis (`S_basis`) and the status",
                 "• UND-05 is report-only: it enters S but not the status",
                 "• the status is a statement of the framework, not a PDF/UA or WCAG certification",
                 "• sensitivity: α ∈ {0.3, 0.5, 0.7}, core weight ∈ {2, 3, 5}, rankings compared with Kendall τ"])
    f.maxy = max(f.maxy, left_bottom, ry)
    return f


# --------------------------------------------------------------------------------------
# Figure 15: compact system architecture in the style of the SciA11y overview (black line drawing)
# --------------------------------------------------------------------------------------

def fig15():
    """Sources feed the DocumentIR hub; the grounded writer turns it into a tagged PDF. Content as in fig00."""
    f = Fig("15_architecture_compact", w=1060)
    K, FS = "#000000", 14
    BW, BH = 180, 58
    X1, X2 = 20, 250                     # left column, second column of a chain
    BUS = X2 + BW + 36                   # vertical line where the sources meet

    def box(x, y, lines, w=BW, h=BH):
        f.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#FFFFFF" stroke="{K}" stroke-width="1.3"/>',
              y + h)
        y0 = y + h / 2 - (len(lines) - 1) * FS * 0.62 + FS * 0.36
        for i, s in enumerate(lines):
            f.add(f'<text x="{x + w / 2}" y="{y0 + i * FS * 1.24:.1f}" font-size="{FS}" fill="{K}" '
                  f'text-anchor="middle">{esc(s)}</text>')

    def line(pts, head=False):
        d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        mk = ' marker-end="url(#ahk)"' if head else ""
        f.add(f'<polyline points="{d}" fill="none" stroke="{K}" stroke-width="1.3"{mk}/>')

    f.add(f'<defs><marker id="ahk" viewBox="0 0 10 10" refX="10" refY="5" markerUnits="userSpaceOnUse" '
          f'markerWidth="10" markerHeight="10" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="{K}"/></marker>'
          f'</defs>')
    # sources: (left box, optional second box of a chain) - pipeline stages that fill the IR (fig00)
    rows = [
        (["OCR (scans)", "RapidOCR / PaddleOCR"], ["pikepdf + pdfminer", "Grounded Layout"]),
        (["Rule-based Structure", "+ TableFormer"], ["LLM Refine + Tables", "(gemma-4, hybrid)"]),
        (["Existing Tags", "(preserve)"], None),
        (["Language · Title", "Formulas · Spaces"], ["VLM Alt Text", "(gemma-4)"]),
    ]
    gap = 34
    ys = [20 + i * (BH + gap) for i in range(len(rows))]
    mids = []
    for (a, b), y in zip(rows, ys):
        box(X1, y, a)
        cy = y + BH / 2
        if b:
            line([(X1 + BW, cy), (X2, cy)], head=True)
            box(X2, y, b)
            line([(X2 + BW, cy), (BUS, cy)])
        else:
            line([(X1 + BW, cy), (BUS, cy)])
        mids.append(cy)
    cy = (mids[0] + mids[-1]) / 2
    line([(BUS, mids[0]), (BUS, mids[-1])])
    # hub: hexagon
    HX, HW, HH, TIP = BUS + 40, 230, 76, 22
    line([(BUS, cy), (HX, cy)], head=True)
    pts = [(HX, cy), (HX + TIP, cy - HH / 2), (HX + HW - TIP, cy - HH / 2), (HX + HW, cy),
           (HX + HW - TIP, cy + HH / 2), (HX + TIP, cy + HH / 2)]
    f.add('<polygon points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts) +
          f'" fill="#FFFFFF" stroke="{K}" stroke-width="1.3"/>')
    for i, s in enumerate(["Intermediate Representation", "(DocumentIR, grounded IDs)"]):
        f.add(f'<text x="{HX + HW / 2}" y="{cy - 4 + i * 19:.1f}" font-size="{FS}" fill="{K}" '
              f'text-anchor="middle">{esc(s)}</text>')
    # writer
    WX = HX + HW + 40
    line([(HX + HW, cy), (WX, cy)], head=True)
    box(WX, cy - BH / 2, ["Grounded Writer", "pikepdf + UA Fixups"])
    # output icon: document with folded corner, structure-tree glyph and label
    IX, IW, IH, FOLD = WX + BW + 48, 70, 88, 18
    line([(WX + BW, cy), (IX - 6, cy)], head=True)
    top = cy - IH / 2
    f.add(f'<path d="M{IX},{top} L{IX + IW - FOLD},{top} L{IX + IW},{top + FOLD} L{IX + IW},{top + IH} '
          f'L{IX},{top + IH} Z" fill="#FFFFFF" stroke="{K}" stroke-width="4" stroke-linejoin="round"/>'
          f'<path d="M{IX + IW - FOLD},{top} L{IX + IW - FOLD},{top + FOLD} L{IX + IW},{top + FOLD}" fill="none" '
          f'stroke="{K}" stroke-width="4" stroke-linejoin="round"/>')
    tx, ty = IX + 20, top + 20                       # tree glyph: root and three children
    f.add(f'<circle cx="{tx}" cy="{ty}" r="4.5" fill="{K}"/>'
          f'<path d="M{tx},{ty + 4} V{ty + 30} M{tx},{ty + 12} H{tx + 18} M{tx},{ty + 21} H{tx + 18} '
          f'M{tx},{ty + 30} H{tx + 18}" stroke="{K}" stroke-width="3" fill="none"/>')
    LW, LH = 84, 26
    lx, ly = IX + IW / 2 - LW / 2 + 12, top + IH - 30
    f.add(f'<rect x="{lx}" y="{ly}" width="{LW}" height="{LH}" rx="7" fill="#FFFFFF" stroke="{K}" '
          f'stroke-width="4"/><text x="{lx + LW / 2}" y="{ly + 18.5}" font-size="15" font-weight="700" fill="{K}" '
          f'text-anchor="middle">PDF/UA</text>', ly + LH)
    # validation below the output
    VY = top + IH + 34
    vx = IX + IW / 2 - BW / 2
    line([(IX + IW / 2, ly + LH + 2), (IX + IW / 2, VY)], head=True)
    box(vx, VY, ["Validation", "veraPDF + pdfeval"])
    f.maxy = max(f.maxy, ys[-1] + BH, VY + BH) - 6
    f.w = int(math.ceil(vx + BW + 20))
    return f


# --------------------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------------------

# --------------------------------------------------------------------------------------
# Figure 16: flowchart of the overall architecture (path of one document)
# --------------------------------------------------------------------------------------

def fig16():
    f = Fig("16_architecture_flow", w=1240)
    header(f, None, "Flowchart of the overall architecture",
           "Path of one document through the layers of pdfa11y; side components on the right, "
           "independent evaluation (pdfeval) at the bottom")
    MX, MW = 250, 560            # main column
    CX = MX + MW / 2
    SX, SW = 850, 350            # side column
    LX = 40                      # layer labels
    bands = []                   # (y0, y1, label)
    y = 110

    def band_start():
        return y - 10

    # ---- input
    y0 = band_start()
    y += iobar(f, MX, y, MW, "INPUT", "PDF document (single file or batch)",
               ["uploaded by a user, a script or another service"])
    bands.append((y0, y + 4, "Input"))
    y = vgap(f, CX, y + 4, 30)

    # ---- entry layer
    y0 = band_start()
    hw = (MW - 20) / 2
    h1 = chip(f, MX, y, hw, ["REST API", "FastAPI · 21 routes · over the network"], "D", h=58)
    chip(f, MX + hw + 20, y, hw, ["Command line", "Typer · local, scripts, administration"], "D", h=58)
    y += h1
    arrow(f, [(MX + hw / 2, y), (MX + hw / 2, y + 22), (CX - 2, y + 22), (CX - 2, y + 40)])
    arrow(f, [(MX + hw * 1.5 + 20, y), (MX + hw * 1.5 + 20, y + 22), (CX + 2, y + 22), (CX + 2, y + 40)])
    y += 42
    DH = 80
    diamond(f, CX, y + DH / 2, 380, DH, ["API key valid, pipeline allowed,", "within its limits? (REST only)"], 13.5)
    arrow(f, [(CX - 190, y + DH / 2), (MX - 20, y + DH / 2)])
    tag(f, MX - 18, y + DH / 2 - 10, "no", 12.5, "end")
    tag(f, MX - 18, y + DH / 2 + 18, "request refused", 12.5, "end")
    y += DH
    bands.append((y0, y + 6, "Entry layer"))
    y = vgap(f, CX, y + 2, 30)
    tag(f, CX + 10, y - 10, "yes", 12.5)

    # ---- application layer
    y0 = band_start()
    ha = card(f, MX, y, MW, None, "Application service: store the document", "D",
              ["SHA-256 of the content, read-only copy, stored once"], minh=58)
    store_y = y + ha / 2
    y += ha
    y = vgap(f, CX, y, 22)
    hb = card(f, MX, y, MW, None, "Create job and one run per requested pipeline", "D",
              ["status `queued`; job and run IDs are returned at once (asynchronous)"], minh=58)
    db_y = y + hb / 2
    y += hb
    bands.append((y0, y + 10, "Application layer"))
    y = vgap(f, CX, y + 2, 30)

    # ---- orchestration layer
    y0 = band_start()
    hc = card(f, MX, y, MW, None, "Worker claims the next queued run", "D",
              ["own operating-system process with a hard time limit; two runs in parallel on the VM"], minh=58)
    y += hc
    y = vgap(f, CX, y, 22)
    hd = card(f, MX, y, MW, None, "Pipeline engine loads and validates the pipeline", "D",
              ["YAML: steps, adapters, parameters, conditions, fallbacks; registry resolves adapter names"],
              minh=58)
    engine_y = y + hd / 2
    y += hd
    bands.append((y0, y + 10, "Orchestration layer"))
    y = vgap(f, CX, y + 2, 30)

    # ---- prelude (stage adapters)
    y0 = band_start()
    pw = (MW - 2 * 24) / 3
    pre = [("1 · parse", "pikepdf", "D", False), ("2 · text_recovery", "OCR, scanned pages only", "L", True),
           ("3 · layout", "pdfminer, grounded", "DH", False)]
    for i, (n, s, c, opt) in enumerate(pre):
        x = MX + i * (pw + 24)
        chip(f, x, y, pw, [n, s], c, opt=opt, h=58, size=13)
        if i < 2:
            arrow(f, [(x + pw + 1, y + 29), (x + pw + 23, y + 29)])
    stages_top = y
    y += 58
    bands.append((y0, y + 10, "Stage adapters"))
    y = vgap(f, CX, y + 2, 30)

    # ---- routing (orchestration)
    y0 = band_start()
    diamond(f, CX, y + 40, 300, 80, ["pipeline `auto`?"], 14)
    # 'no' path: selected pipeline directly
    arrow(f, [(CX - 150, y + 40), (MX - 22, y + 40), (MX - 22, y + 80 + 30 + 120 + 40)], head=False)
    tag(f, CX - 160, y + 32, "no: requested pipeline", 12.5, "end")
    y += 80
    y = vgap(f, CX, y, 26)
    tag(f, CX + 10, y - 8, "yes", 12.5)
    hr = card(f, MX, y, MW, None, "Router: rules R0–R4 on document features", "H",
              ["first matching rule wins; choice, reason and features are recorded"], minh=54)
    y += hr + 18
    routes = [("preserve", "usable tags"), ("hybrid", "figures/formulas"), ("figures", "captioned fig."),
              ("baseline_title", "LLM for title"), ("baseline", "no GenAI")]
    rw = (MW - 4 * 8) / 5
    for i, (n, s) in enumerate(routes):
        x = MX + i * (rw + 8)
        arrow(f, [(CX, y - 18), (x + rw / 2, y - 1)], color=RULE2)
        chip(f, x, y, rw, [n, s], "", h=50, size=12, center=True)
    y += 50
    bands.append((y0, y + 10, "Orchestration (router)"))
    arrow(f, [(MX - 22, y + 22), (CX - 4, y + 22)], head=False)
    arrow(f, [(CX, y + 2), (CX, y + 40)])
    y += 42

    # ---- continuation (stage adapters)
    y0 = band_start()
    cont = [("4 · structure", "rules, existing tags, TableFormer; LLM refinement and tables (hybrid)", "HLG"),
            ("5 · enrich", "language, title, alt text, formulas, links, contrast, word spaces", "HLG"),
            ("6 · write", "tags, MCIDs, ParentTree + repairs (fonts, Unicode, lists, tables); "
                          "PDF/UA identifier only after veraPDF passes", "D"),
            ("7 · validate", "structural checks, veraPDF", "D")]
    cont_mid = []
    for i, (n, s, c) in enumerate(cont):
        cont_mid.append(y + 30)
        h = card(f, MX, y, MW, None, n, c, [s], minh=50, size=13.5, tsize=15)
        y += h
        if i < len(cont) - 1:
            y = vgap(f, CX, y, 20)
    stages_bottom = y
    bands.append((y0, y + 10, "Stage adapters"))
    y = vgap(f, CX, y + 2, 30)

    # ---- output
    y0 = band_start()
    ho = iobar(f, MX, y, MW, "RESULT", "Run directory",
               ["tagged PDF · final IR and snapshots · manifest · execution report · validator report · "
                "ledger of model calls"])
    out_y = y + ho / 2
    y += ho
    bands.append((y0, y + 6, "Output"))
    y += 34

    # ---- pdfeval
    arrow(f, [(CX, y - 33), (CX, y - 1)], dashed=True)
    tag(f, CX + 10, y - 14, "optional, separate program · no shared code", 12.5)
    hp = panel(f, MX - 210, y, MW + 210 + SW + 40,
               "Artifact 2 · pdfeval (independent package)",
               ["any PDF (+ original) → deterministic checks and veraPDF (T) · GenAI rubric judgements (S) → "
                "Q = 0.5 T + 0.5 S, core/supplemental status → JSON / HTML / CSV report"],
               fill="#FFFFFF", dashed=True)
    y += hp

    # ---- side column
    def side(yc, title, lines, target_y, label=None, both=False, dashed=False):
        hh = panel(f, SX, 0, SW, title, lines, size=12.5, draw=False, tsize=13.5)
        top = max(yc - hh / 2, side.last + 12)
        panel(f, SX, top, SW, title, lines, size=12.5, tsize=13.5, fill="#FFFFFF", stroke=RULE2, dashed=dashed)
        mid = top + hh / 2
        pts = [(SX - 2, mid), (MX + MW + 20, mid), (MX + MW + 20, target_y), (MX + MW + 2, target_y)]
        if abs(mid - target_y) < 2:
            pts = [(SX - 2, mid), (MX + MW + 2, mid)]
        d = "M " + " L ".join(f"{a:.1f} {b:.1f}" for a, b in pts)
        me = ' marker-start="url(#ah)"' if both else ""
        f.add(f'<path d="{d}" fill="none" stroke="{RULE2}" stroke-width="1.5" marker-end="url(#ah)"{me}'
              f'{" stroke-dasharray=" + chr(34) + "5 4" + chr(34) if dashed else ""}/>')
        side.last = top + hh
        return hh
    side.last = 0
    side(store_y, "Local hash storage (storage port)", ["originals under their hash; one directory per run"],
         store_y)
    side(db_y + 40, "SQLite database", ["documents, jobs, runs, stage runs, artifacts, API keys, grants; "
                                        "the run queue (status queued)"], db_y)
    side(engine_y, "Execution control (in the engine)",
         ["capability check · fallback if a technology is missing · rollback of a failing optional step · "
          "stage cache · IR snapshot after every step · rerun from any stage"], engine_y, both=True)
    side(stages_top + 29, "Intermediate representation (IR)",
         ["one typed, versioned data model shared by all stages; every element grounded in page content; "
          "validated at fixed points; read and written by every stage"], stages_top + 29, both=True)
    side(cont_mid[0], "AI gateway (model port)",
         ["consent, budget, JSON schema, call ledger → uniGPT (default), OpenAI, Anthropic, Gemini, Ollama, "
          "LiteLLM"], cont_mid[0], both=True)
    side(cont_mid[2], "External tools (isolated processes)",
         ["RapidOCR, PaddleOCR, Tesseract, TableFormer, PP-FormulaNet, Docling, OpenDataLoader, veraPDF; "
          "JSON exchange"], cont_mid[2], both=True)

    # ---- layer bands (drawn behind)
    for y0, y1, label in bands:
        idx = 0
        s = (f'<rect x="{LX}" y="{y0:.1f}" width="{MX + MW + 30 - LX}" height="{y1 - y0:.1f}" rx="10" '
             f'fill="{PANEL}" stroke="none"/>')
        f.insert(idx, s)
        lines = wrap(label, 125, 14, True)
        n = len(lines)
        for k, l in enumerate(lines):
            f.insert(1, tline(LX + 14, (y0 + y1) / 2 - (n - 1) * 9 + k * 18 + 5, l, 14, MUTED, bold=True))
    f.maxy = max(f.maxy, y)
    legend(f, cls="DHLG", optional=True, decision=True)
    return f


# --------------------------------------------------------------------------------------
# Figure 17: flowchart of pdfeval (evaluation of one PDF)
# --------------------------------------------------------------------------------------

def fig17():
    f = Fig("17_pdfeval_flow", w=1240)
    header(f, None, "Flowchart of the evaluation artifact (pdfeval)",
           "Path of one PDF through `runner.evaluate`; catalogue 2.2.0 (43 requirements, 116 rules), "
           "scoring 1.6.0; side components on the right")
    MX, MW = 250, 560
    CX = MX + MW / 2
    SX, SW = 850, 350
    LX = 40
    bands = []
    marks = {}
    y = 110

    def step(title, cls, lines, key=None, opt=False, minh=54):
        nonlocal y
        h = card(f, MX, y, MW, None, title, cls, lines, opt=opt, minh=minh, size=13.5, tsize=15)
        if key:
            marks[key] = y + h / 2
        y += h
        return h

    def down(g=22, label=None):
        nonlocal y
        y = vgap(f, CX, y, g)
        if label:
            tag(f, CX + 10, y - 8, label, 12.5)

    def decision(lines, no_text, key=None, w=400, h=78):
        nonlocal y
        diamond(f, CX, y + h / 2, w, h, lines, 13.5)
        arrow(f, [(CX + w / 2, y + h / 2), (SX - 2, y + h / 2)])
        tag(f, CX + w / 2 + 8, y + h / 2 - 9, "no", 12.5)
        ch = chip(f, SX, y + h / 2 - 21, SW, [no_text], "", h=42, size=13, bold_first=False)
        if key:
            marks[key] = y + h / 2
        y += h

    # ---- input
    y0 = y - 10
    y += iobar(f, MX, y, MW, "INPUT", "PDF to evaluate (+ optional original)",
               ["output of pdfa11y or of any other tool; the original enables the integrity check"])
    bands.append((y0, y + 6, "Input"))
    down(30)

    # ---- entry
    y0 = y - 10
    hw = (MW - 20) / 2
    chip(f, MX, y, hw, ["Command line", "evaluate · batch · compare"], "D", h=58)
    chip(f, MX + hw + 20, y, hw, ["Called by pdfa11y", "separate process, no model (D40)"], "D", h=58, opt=True)
    y += 58
    arrow(f, [(MX + hw / 2, y), (MX + hw / 2, y + 22), (CX - 2, y + 22), (CX - 2, y + 40)])
    arrow(f, [(MX + hw * 1.5 + 20, y), (MX + hw * 1.5 + 20, y + 22), (CX + 2, y + 22), (CX + 2, y + 40)])
    y += 42
    bands.append((y0, y + 4, "Entry"))
    y += 26

    # ---- preparation
    y0 = y - 10
    step("Load catalogue and scoring configuration", "D",
         ["requirements, rules with applicability, input, expected outcome and assessment logic; weights, "
          "thresholds, caps"], key="cat")
    down()
    step("Extract document facts once", "D",
         ["structure tree, marked content, text, fonts, Unicode, annotations, colours (pikepdf, pdfminer.six); "
          "standard from the PDF version: PDF/UA-1 or PDF/UA-2"], key="facts")
    down()
    step("Run veraPDF and map its rules to requirements", "D",
         ["profile of the selected standard; each validator rule mapped, unmapped rules listed with a reason"],
         key="vera")
    bands.append((y0, y + 10, "Preparation"))
    down(32)

    # ---- technical evaluation
    y0 = y - 10
    step("Deterministic rules of all 43 requirements", "DH",
         ["80 D rules: 62 own checks + 18 mapped veraPDF rules; per instance pass, fail, not applicable "
          "or inconclusive; a tool error gives inconclusive, never pass"], key="d")
    down()
    decision(["original given?"], "integrity not performed")
    down(26, "yes")
    step("Integrity check against the original", "D",
         ["pages and visible words compared; colour changes of existing text separated from content changes"])
    bands.append((y0, y + 10, "Technical evaluation (T)"))
    down(32)

    # ---- semantic evaluation
    y0 = y - 10
    decision(["judge model configured, reachable", "and consent for external use?"],
             "S rules inconclusive; T is still reported", key="model", w=430, h=84)
    down(26, "yes")
    decision(["Q not already fixed by a", "failing blocker or the integrity cap?"],
             "S skipped (no cost); Q = cap", w=430, h=84)
    down(26, "yes")
    step("Per S rule: build input and draw a sample", "H",
         ["input builder per task (text, tagged data, page image); no items → not applicable; "
          "sample of k items, seed from rule and file hash"], key="build")
    down()
    step("Judge each item with the model", "G",
         ["rubric 0–4 with explanation and confidence; repeats by depth (quick 1, deep adaptive, full 3), "
          "median; large spread → inconclusive; S rules run in parallel"], key="judge")
    down()
    step("Rule score", "D",
         ["mean of the medians / 4; pass at ≥ 0.75; one critical item (e.g. PER-19 wrong amount) → fail"])
    bands.append((y0, y + 10, "Semantic evaluation (S)"))
    down(32)

    # ---- scoring
    y0 = y - 10
    step("Aggregate per requirement", "D",
         ["T and S of the requirement; open D candidates resolved by a conclusive S rule; "
          "assessment met / minor / not met"])
    down()
    step("Document scores and status", "D",
         ["T, S weighted core 3 : supplemental 1; Q = 0.5 T + 0.5 S; Q capped at 0.40 by a failing blocker "
          "(PER-06, PER-19) or failed integrity; status baseline_met … baseline_not_met"])
    bands.append((y0, y + 10, "Scoring"))
    down(32)

    # ---- output
    y0 = y - 10
    y += iobar(f, MX, y, MW, "RESULT", "Evaluation report",
               ["JSON and HTML: scores, status, requirements, rules, findings with evidence, validator results, "
                "model calls, limitations, open items, digest of the deterministic results; CSV in batch mode"])
    bands.append((y0, y + 6, "Output"))

    # ---- side column
    last = [0.0]

    def side(yc, title, lines, target_y, both=False):
        hh = panel(f, SX, 0, SW, title, lines, size=12.5, draw=False, tsize=13.5)
        top = max(yc - hh / 2, last[0] + 12)
        panel(f, SX, top, SW, title, lines, size=12.5, tsize=13.5, fill="#FFFFFF", stroke=RULE2)
        mid = top + hh / 2
        pts = [(SX - 2, mid), (MX + MW + 20, mid), (MX + MW + 20, target_y), (MX + MW + 2, target_y)]
        if abs(mid - target_y) < 2:
            pts = [(SX - 2, mid), (MX + MW + 2, mid)]
        d = "M " + " L ".join(f"{a:.1f} {b:.1f}" for a, b in pts)
        me = ' marker-start="url(#ah)"' if both else ""
        f.add(f'<path d="{d}" fill="none" stroke="{RULE2}" stroke-width="1.5" marker-end="url(#ah)"{me}/>')
        last[0] = top + hh

    side(marks["cat"], "Catalogue (YAML, versioned)",
         ["43 requirements (28 core, 15 supplemental; blockers PER-06, PER-19), 116 rules (80 D, 36 S), "
          "veraPDF mapping, scoring.yaml"], marks["cat"])
    side(marks["vera"], "veraPDF (Java, external)", ["PDF/UA-1 or PDF/UA-2 profile"], marks["vera"], both=True)
    side(marks["d"], "Renderer (pypdfium2)", ["page images for contrast, OCR comparison and model input"],
         marks["d"], both=True)
    side(marks["judge"] - 70, "Semantic cache", ["answers keyed by input, model and rule configuration; "
                                                  "a repeated item costs nothing"], marks["judge"], both=True)
    side(marks["judge"] + 40, "Judge model (provider port)",
         ["DeepSeek-V4-Flash via uniGPT (default); other providers configurable; every call in a cost ledger "
          "without document text"], marks["judge"], both=True)

    for y0, y1, label in bands:
        f.insert(0, f'<rect x="{LX}" y="{y0:.1f}" width="{MX + MW + 30 - LX}" height="{y1 - y0:.1f}" rx="10" '
                    f'fill="{PANEL}" stroke="none"/>')
        lines = wrap(label, 125, 14, True)
        n = len(lines)
        for k, l in enumerate(lines):
            f.insert(1, tline(LX + 14, (y0 + y1) / 2 - (n - 1) * 9 + k * 18 + 5, l, 14, MUTED, bold=True))
    f.maxy = max(f.maxy, y)
    legend(f, cls="DHG", optional=True, decision=True)
    return f


FIGS = [fig00, fig01, fig02, fig03a, fig03b, fig04, fig05, fig05b, fig06, fig07, fig08, fig09, fig10, fig11,
        fig12, fig13, fig14, fig15, fig16, fig17]


def render_chrome(svg: str, w: int, h: int, pdf: Path, png: Path, tmp: Path, name: str):
    page = (f'<!doctype html><html><head><meta charset="utf-8"><style>@page{{size:{w}px {h}px;margin:0}}'
            f'html,body{{margin:0;padding:0;background:#fff;width:{w}px;height:{h}px;overflow:hidden}}'
            f'svg{{display:block}}</style></head><body>{svg}</body></html>')
    src = tmp / f"{name}.html"
    src.write_text(page, encoding="utf-8")
    base = [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            f"--user-data-dir={tmp / 'profile'}", "--hide-scrollbars"]
    subprocess.run(base + ["--no-pdf-header-footer", f"--print-to-pdf={pdf}", src.as_uri()], check=True,
                   capture_output=True, timeout=120)
    subprocess.run(base + [f"--screenshot={png}", f"--window-size={w},{h}", "--force-device-scale-factor=2",
                           src.as_uri()], check=True, capture_output=True, timeout=120)


def main(argv: list[str]) -> int:
    svg_only = "--svg-only" in argv
    only = [a for a in argv if not a.startswith("--")]
    for d in ("svg", "pdf", "png"):
        (OUT / d).mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="pdfa11y-figs-"))
    try:
        for fn in FIGS:
            f = fn()
            if only and not any(f.name.startswith(p) for p in only):
                continue
            svg, h = f.render()
            (OUT / "svg" / f"{f.name}.svg").write_text(svg, encoding="utf-8")
            if not svg_only:
                render_chrome(svg, f.w, h, OUT / "pdf" / f"{f.name}.pdf", OUT / "png" / f"{f.name}.png", tmp, f.name)
            print(f"{f.name}: {f.w} x {h}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
