"""D75: Unicode of TeX math fonts from the shape of their glyphs.

Some TeX math fonts reach PDFs re-encoded for Windows: the glyphs of Computer Modern Symbol and Math Italic carry
Latin-1 names (`/onequarter` draws “=”, `/thorn` “+”, `/onehalf` “[”, `/C0` “−”, `/colon` in Math Italic “.”), and
their ToUnicode maps them to “¼”, “þ” or U+FFFD (01030000000029.pdf, 01030000000030.pdf). The text a screen reader
gets is then wrong, and the glyph names cannot repair it.

This step identifies such glyphs by their shape: every glyph a math font shows is rasterised from the embedded
program and compared with the glyphs of Latin Modern Math (the Computer Modern design with Unicode values,
``resources/fonts/latinmodern-math.otf``) by the overlap of their filled areas (IoU), both centred on their bounding
box in em units, with a penalty when their vertical position differs (“.” vs “⋅”). A mapping is replaced only if

* the best reference is clear: IoU >= 0.9 with a margin of 0.1 to the next different character, or IoU >= 0.75 with
  a margin of 0.2, and
* the current mapping is missing, U+FFFD, private use or a Latin-1 letter or fraction (“¼”, “þ”), or the current
  character is a reference character whose shape fits clearly worse (by 0.3); other valid characters (“•”, “·”)
  are kept.

The corrected ToUnicode CMap is written into a copy of the working PDF before any text is extracted, so the IR, the
ActualTexts built from it and the output PDF agree. Only fonts named like TeX/Computer Modern fonts are examined.
"""

from __future__ import annotations

import io
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import pikepdf

N = pikepdf.Name
REF_FONT = Path(__file__).resolve().parents[2] / "resources" / "fonts" / "latinmodern-math.otf"
MATH_FONT_NAME = re.compile(r"(?:^|\+)(?:TeX|CM[A-Z]{2,}|LMMath|LatinModern)", re.I)
GRID = 64
WINDOW = 1200.0            # em units around the glyph centre
STRONG, STRONG_MARGIN = 0.90, 0.10
CLEAR, CLEAR_MARGIN = 0.75, 0.20
WORSE_BY = 0.30
DY_TOLERANCE, DY_PENALTY = 120.0, 0.6
# characters that look the same; the first one is written
EQUIVALENT = {"∣": "|", "⎥": "|", "⏐": "|", "│": "|"}
_IMPLAUSIBLE_OK = set("×÷±¬·°µ")


def _candidate(u: int) -> bool:
    return (0x21 <= u < 0x7F or 0x391 <= u <= 0x3C9 or 0x2190 <= u <= 0x23FF or 0x1D434 <= u <= 0x1D467
            or 0x1D6E2 <= u <= 0x1D71B or u in (0xB1, 0xD7, 0xF7, 0xAC, 0x22C5))


def _out_char(u: int) -> str:
    ch = chr(u)
    if 0x1D400 <= u <= 0x1D7FF:
        ch = unicodedata.normalize("NFKC", ch)  # math italic letters -> plain letters
    return EQUIVALENT.get(ch, ch)


class _FlatPen:
    """Pen that flattens curves into polygons (fontTools pen protocol)."""

    def __init__(self, scale: float = 1.0):
        self.contours: list[list[tuple[float, float]]] = []
        self.cur: list[tuple[float, float]] = []
        self.s = scale

    def moveTo(self, p):
        self.cur = [(p[0] * self.s, p[1] * self.s)]

    def lineTo(self, p):
        self.cur.append((p[0] * self.s, p[1] * self.s))

    def curveTo(self, *pts):
        # cubic segments (CFF/Type 1); longer sequences are split as fontTools does
        while len(pts) >= 3:
            p1, p2, p3 = pts[0], pts[1], pts[2]
            pts = pts[3:]
            x0, y0 = self.cur[-1]
            a, b, c = [(q[0] * self.s, q[1] * self.s) for q in (p1, p2, p3)]
            for i in range(1, 9):
                t = i / 8
                m = 1 - t
                self.cur.append((m ** 3 * x0 + 3 * m * m * t * a[0] + 3 * m * t * t * b[0] + t ** 3 * c[0],
                                 m ** 3 * y0 + 3 * m * m * t * a[1] + 3 * m * t * t * b[1] + t ** 3 * c[1]))
        for p in pts:
            self.lineTo(p)

    def qCurveTo(self, *pts):
        for p in pts:
            if p is not None:
                self.lineTo(p)

    def closePath(self):
        if len(self.cur) > 2:
            self.contours.append(self.cur)
        self.cur = []

    endPath = closePath

    def addComponent(self, *a, **k):  # composite glyphs are not used by the fonts in question
        pass


def _raster(contours):
    from PIL import Image, ImageChops, ImageDraw
    xs = [x for c in contours for x, _ in c]
    ys = [y for c in contours for _, y in c]
    if not xs:
        return None, 0.0
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    x0, y1 = cx - WINDOW / 2, cy + WINDOW / 2
    img = Image.new("1", (GRID, GRID), 0)
    for c in contours:
        m = Image.new("1", (GRID, GRID), 0)
        ImageDraw.Draw(m).polygon([((x - x0) / WINDOW * GRID, (y1 - y) / WINDOW * GRID) for x, y in c], fill=1)
        img = ImageChops.logical_xor(img, m)  # even-odd fill: counters stay open
    return img, cy


def _count(img) -> int:
    return img.histogram()[-1]


def _iou(a, b) -> float:
    from PIL import ImageChops
    u = _count(ImageChops.logical_or(a, b))
    return _count(ImageChops.logical_and(a, b)) / u if u else 0.0


@lru_cache(maxsize=1)
def _references() -> list[tuple[str, Any, float]]:
    from fontTools.ttLib import TTFont
    font = TTFont(str(REF_FONT))
    gs = font.getGlyphSet()
    scale = 1000.0 / font["head"].unitsPerEm
    out = []
    for u, g in sorted(font.getBestCmap().items()):
        if not _candidate(u):
            continue
        pen = _FlatPen(scale)
        gs[g].draw(pen)
        img, cy = _raster(pen.contours)
        if img is not None:
            out.append((_out_char(u), img, cy))
    return out


def _glyph_drawer(font: pikepdf.Dictionary):
    """(glyph name -> contours in 1000-unit em space) for the embedded CFF or Type 1 program, or None."""
    fd = font.get("/FontDescriptor")
    if not isinstance(fd, pikepdf.Dictionary):
        return None
    ff3, ff = fd.get("/FontFile3"), fd.get("/FontFile")
    if isinstance(ff3, pikepdf.Stream):
        from fontTools.cffLib import CFFFontSet
        cff = CFFFontSet()
        cff.decompile(io.BytesIO(ff3.read_bytes()), None)
        top = cff[cff.fontNames[0]]
        cs, scale = top.CharStrings, float(top.FontMatrix[0]) * 1000.0

        def draw(name):
            if name not in cs:
                return None
            pen = _FlatPen(scale)
            cs[name].draw(pen)
            return pen.contours
        return draw
    if isinstance(ff, pikepdf.Stream):
        from fontTools import t1Lib
        t1 = t1Lib.T1Font.__new__(t1Lib.T1Font)
        t1.data, t1.encoding = ff.read_bytes(), "ascii"
        t1.parse()
        gs = t1.getGlyphSet()

        def draw(name):
            if name not in gs:
                return None
            pen = _FlatPen(1.0)
            gs[name].draw(pen)
            return pen.contours
        return draw
    return None


def identify(contours) -> list[tuple[float, str]]:
    """Best references for a glyph: [(score, character)], one entry per character, best first."""
    img, cy = _raster(contours)
    if img is None:
        return []
    best: dict[str, float] = {}
    for ch, ref, rcy in _references():
        s = _iou(img, ref) * (1.0 if abs(cy - rcy) <= DY_TOLERANCE else DY_PENALTY)
        if s > best.get(ch, 0.0):
            best[ch] = s
    return sorted(((s, ch) for ch, s in best.items()), reverse=True)


def _implausible(cur: str) -> bool:
    if not cur or cur == "�":
        return True
    o = ord(cur[0])
    return 0xE000 <= o <= 0xF8FF or (0xA0 <= o <= 0xFF and cur[0] not in _IMPLAUSIBLE_OK)


def decide(ranked: list[tuple[float, str]], cur: str) -> Optional[tuple[str, float]]:
    """New character for a glyph, or None if the current mapping stays."""
    if len(ranked) < 2:
        return None
    (s1, c1), (s2, _) = ranked[0], ranked[1]
    if not ((s1 >= STRONG and s1 - s2 >= STRONG_MARGIN) or (s1 >= CLEAR and s1 - s2 >= CLEAR_MARGIN)):
        return None
    if c1 == cur:
        return None
    if _implausible(cur):
        return c1, s1
    # a valid character outside the reference set (“•”, “·”, “ϕ”) is kept; one inside it is replaced only if its own
    # shape fits clearly worse (“:” for a glyph that draws “.”)
    cur_score = next((s for s, c in ranked if c == cur), None)
    if cur_score is None and cur in _reference_chars():
        cur_score = 0.0  # a reference character that does not overlap the glyph at all
    if cur_score is not None and cur_score <= s1 - WORSE_BY:
        return c1, s1
    return None


@lru_cache(maxsize=1)
def _reference_chars() -> frozenset:
    return frozenset(ch for ch, _, _ in _references())


def repair(pdf: pikepdf.Pdf) -> list[dict[str, Any]]:
    """Correct the ToUnicode of TeX math fonts in ``pdf`` (in place). Returns one record per changed code."""
    from fontTools import agl
    from pdfa11y.adapters.writer.tounicode import (
        _cmap_bytes, _shown_codes, _simple_font_glyph_names, parse_cmap,
    )
    if not REF_FONT.exists():
        return []
    records: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for f in pdf.objects:
        if not (isinstance(f, pikepdf.Dictionary) and f.get("/Type") == N.Font
                and f.get("/Subtype") in (N.Type1, N.MMType1)):
            continue
        base = str(f.get("/BaseFont", ""))
        if not MATH_FONT_NAME.search(base.lstrip("/")) or f.objgen in seen:
            continue
        seen.add(f.objgen)
        try:
            draw = _glyph_drawer(f)
        except Exception:
            draw = None
        if draw is None:
            continue
        names = _simple_font_glyph_names(f)
        mapping: dict[int, str] = {}
        if isinstance(f.get("/ToUnicode"), pikepdf.Stream):
            try:
                mapping, _ = parse_cmap(f.ToUnicode.read_bytes())
            except Exception:
                mapping = {}
        changed: dict[int, str] = {}
        for code in sorted(_shown_codes(f) or set(names)):
            name = names.get(code)
            if not name:
                continue
            try:
                contours = draw(name)
            except Exception:
                contours = None
            if not contours:
                continue
            cur = mapping.get(code) or agl.toUnicode(name) or ""
            res = decide(identify(contours), cur)
            if res is None:
                continue
            new, score = res
            changed[code] = new
            records.append({"font": base, "code": code, "glyph": name, "old": cur, "new": new,
                            "score": round(score, 3)})
        if not changed:
            continue
        full = {c: (mapping.get(c) or agl.toUnicode(n) or "") for c, n in names.items()}
        full = {c: u for c, u in full.items() if u}
        full.update(changed)
        f.ToUnicode = pdf.make_stream(_cmap_bytes(full, 1))
    return records


def repair_file(src: Path, dst: Path) -> list[dict[str, Any]]:
    """Copy of ``src`` with corrected math fonts at ``dst`` if anything changed; the records of the changes."""
    with pikepdf.open(src) as pdf:
        recs = repair(pdf)
        if recs:
            pdf.save(dst)
    return recs
