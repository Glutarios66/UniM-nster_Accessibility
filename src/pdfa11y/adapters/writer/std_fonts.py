"""Non-embedded PDF standard fonts -> embedded Liberation subset (PDF/UA-1 7.21.4.1; design decision D30).

The 14 standard fonts may stay non-embedded in plain PDF, not in PDF/UA. Their metric-compatible free substitutes
(Liberation Sans/Serif/Mono 2.1.5, SIL OFL 1.1, ``resources/fonts``) are embedded as a TrueType subset in place of
Helvetica, Times or Courier (and their Arial/Times New Roman/Courier New aliases). Glyph shapes change slightly; the
positions of the text do not:

* every code the document shows must map (font encoding -> glyph name -> Unicode) to a glyph of the substitute;
* every such glyph must have the advance width of the original font within 1/1000 em: the font's own /Widths if it
  has them, else the Adobe core metrics shipped with pdfminer.six. Liberation Sans/Serif differ from
  Helvetica/Times for five glyphs (divide, plusminus, macron, mu, periodcentered); a document that shows one of
  them keeps its font and the issue is reported.

The font becomes a non-symbolic TrueType font with /WinAnsiEncoding as base encoding and /Differences in Adobe
Glyph List names wherever the original encoding differs (PDF/UA-1 7.21.6), /Widths from the embedded program
(7.21.5). A font object that is also the AcroForm default resource (/DR) is copied first, so that the viewer's
font for newly typed form text is not replaced by a subset.
"""

from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Optional

import pikepdf

N = pikepdf.Name
FONT_DIR = Path(__file__).resolve().parents[2] / "resources" / "fonts"
WIDTH_TOLERANCE = 1.0  # 1/1000 em

# Liberation file stem -> (Adobe core metrics name in pdfminer, BaseFont names it stands in for)
_FAMILIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "LiberationSans-Regular": ("Helvetica", ("Helvetica", "Arial", "ArialMT")),
    "LiberationSans-Bold": ("Helvetica-Bold", ("Helvetica-Bold", "Arial,Bold", "Arial-BoldMT")),
    "LiberationSans-Italic": ("Helvetica-Oblique", ("Helvetica-Oblique", "Arial,Italic", "Arial-ItalicMT")),
    "LiberationSans-BoldItalic": ("Helvetica-BoldOblique", ("Helvetica-BoldOblique", "Arial,BoldItalic",
                                                            "Arial-BoldItalicMT")),
    "LiberationSerif-Regular": ("Times-Roman", ("Times-Roman", "TimesNewRoman", "TimesNewRomanPSMT")),
    "LiberationSerif-Bold": ("Times-Bold", ("Times-Bold", "TimesNewRoman,Bold", "TimesNewRomanPS-BoldMT")),
    "LiberationSerif-Italic": ("Times-Italic", ("Times-Italic", "TimesNewRoman,Italic", "TimesNewRomanPS-ItalicMT")),
    "LiberationSerif-BoldItalic": ("Times-BoldItalic", ("Times-BoldItalic", "TimesNewRoman,BoldItalic",
                                                        "TimesNewRomanPS-BoldItalicMT")),
    "LiberationMono-Regular": ("Courier", ("Courier", "CourierNew", "CourierNewPSMT")),
    "LiberationMono-Bold": ("Courier-Bold", ("Courier-Bold", "CourierNew,Bold", "CourierNewPS-BoldMT")),
    "LiberationMono-Italic": ("Courier-Oblique", ("Courier-Oblique", "CourierNew,Italic", "CourierNewPS-ItalicMT")),
    "LiberationMono-BoldItalic": ("Courier-BoldOblique", ("Courier-BoldOblique", "CourierNew,BoldItalic",
                                                          "CourierNewPS-BoldItalicMT")),
}
# BaseFont -> (Liberation file stem, metrics name)
SUBSTITUTES: dict[str, tuple[str, str]] = {a: (stem, m) for stem, (m, names) in _FAMILIES.items() for a in names}


def substitute_for(base_font: str) -> Optional[tuple[str, str]]:
    """(Liberation file stem, metrics name) for a standard font name, else None."""
    return SUBSTITUTES.get(re.sub(r"^[A-Z]{6}\+", "", base_font.lstrip("/")))


# --- encodings ------------------------------------------------------------------------------------------------

def _tables() -> dict[str, dict[int, str]]:
    from pdfminer.latin_enc import ENCODING
    t: dict[str, dict[int, str]] = {"std": {}, "mac": {}, "win": {}}
    for name, std, mac, win, _pdf in ENCODING:
        for key, code in (("std", std), ("mac", mac), ("win", win)):
            if code is not None:
                t[key].setdefault(code, name)
    return t


_TABLES: Optional[dict[str, dict[int, str]]] = None
_BASE = {N.StandardEncoding: "std", N.WinAnsiEncoding: "win", N.MacRomanEncoding: "mac"}


def code_names(font) -> Optional[dict[int, str]]:
    """code -> glyph name under the font's encoding (built-in = StandardEncoding for the Latin standard fonts)."""
    global _TABLES
    if _TABLES is None:
        _TABLES = _tables()
    enc = font.get("/Encoding")
    diffs: dict[int, str] = {}
    if enc is None:
        base = "std"
    elif isinstance(enc, pikepdf.Name):
        base = _BASE.get(enc)
    elif isinstance(enc, pikepdf.Dictionary):
        be = enc.get("/BaseEncoding")
        base = _BASE.get(be) if be is not None else "std"
        code = None
        for item in enc.get("/Differences") or []:
            if isinstance(item, pikepdf.Name):
                if code is not None:
                    diffs[code] = str(item)[1:]
                    code += 1
            else:
                try:
                    code = int(item)
                except (TypeError, ValueError):
                    return None
    else:
        return None
    if base is None:
        return None
    names = dict(_TABLES[base])
    if base == "win":  # ISO 32000-1 Annex D.2 note 6: unused WinAnsi codes above octal 40 show the bullet
        for c in range(33, 256):
            names.setdefault(c, "bullet")
    names.update(diffs)
    return names


def _unicode(name: str) -> Optional[str]:
    from fontTools import agl
    u = agl.toUnicode(name)
    return u if len(u) == 1 else None


# --- widths ---------------------------------------------------------------------------------------------------

def reference_width(font, code: int, uni: str, metrics: dict) -> Optional[float]:
    """Advance width the document was laid out with: the font's /Widths, else the Adobe core metrics."""
    ws = font.get("/Widths")
    if ws is not None:
        i = code - int(font.get("/FirstChar", 0))
        return float(ws[i]) if 0 <= i < len(ws) else None
    w = metrics.get(uni)
    return float(w) if w is not None else None


def _metrics(name: str) -> dict:
    from pdfminer.fontmetrics import FONT_METRICS
    return FONT_METRICS[name][1]


# --- embedding ------------------------------------------------------------------------------------------------

def check(font, codes: set[int]) -> tuple[Optional[str], dict]:
    """(reason it cannot be substituted or None, plan) - nothing is changed."""
    sub = substitute_for(str(font.get("/BaseFont", "")))
    if sub is None:
        return "no metric-compatible substitute", {}
    stem, mname = sub
    path = FONT_DIR / f"{stem}.ttf"
    if not path.is_file():
        return f"substitute {stem} not installed", {}
    names = code_names(font)
    if names is None:
        return "encoding not readable", {}
    from fontTools.ttLib import TTFont
    tt = TTFont(path)
    cmap = tt.getBestCmap() or {}
    upm = tt["head"].unitsPerEm
    hmtx = tt["hmtx"]
    metrics = _metrics(mname)
    uni: dict[int, str] = {}
    width: dict[int, float] = {}
    for c in sorted(codes):
        u = _unicode(names[c]) if c in names else None
        if u is None:
            return f"code {c} has no Unicode glyph name", {}
        g = cmap.get(ord(u))
        if g is None:
            return f"{stem} has no glyph for U+{ord(u):04X}", {}
        w = hmtx[g][0] * 1000.0 / upm
        ref = reference_width(font, c, u, metrics)
        if ref is None or abs(ref - w) > WIDTH_TOLERANCE:
            return f"advance width of U+{ord(u):04X} differs ({ref} vs {w:.0f})", {}
        uni[c], width[c] = u, w
    return None, {"stem": stem, "path": path, "tt": tt, "unicode": uni, "width": width, "names": names}


def embed(pdf: pikepdf.Pdf, font, plan: dict) -> pikepdf.Dictionary:
    """Turn ``font`` (in place) into a TrueType font with an embedded Liberation subset; return it."""
    from fontTools import agl, subset
    tt, uni, width, stem = plan["tt"], plan["unicode"], plan["width"], plan["stem"]
    head, os2, post, hhea = tt["head"], tt["OS/2"], tt["post"], tt["hhea"]
    upm = head.unitsPerEm
    scale = 1000.0 / upm
    opts = subset.Options()
    opts.layout_features = []
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    opts.recalc_bounds = True
    opts.drop_tables += ["DSIG", "GSUB", "GPOS", "GDEF", "kern", "morx", "feat"]
    s = subset.Subsetter(opts)
    s.populate(unicodes=sorted({ord(u) for u in uni.values()} | {32}))
    s.subset(tt)
    buf = io.BytesIO()
    tt.save(buf)
    prog = buf.getvalue()
    ps = tt["name"].getDebugName(6) or stem
    tag = "".join(chr(65 + b % 26) for b in hashlib.sha256((ps + "".join(sorted(uni.values()))).encode()).digest()[:6])
    new_name = N(f"/{tag}+{re.sub(r'[^A-Za-z0-9-]', '', ps)}")

    # encoding: WinAnsi base, Differences (AGL names) where the original code shows another glyph
    win = _TABLES["win"] if _TABLES else _tables()["win"]
    first, last = min(uni), max(uni)
    diffs: list = []
    prev = None
    for c in range(first, last + 1):
        if c not in uni:
            continue
        want = agl.UV2AGL.get(ord(uni[c]))
        if want is None:
            raise ValueError(f"no AGL name for U+{ord(uni[c]):04X}")
        if win.get(c) == want:
            continue
        if prev is None or c != prev + 1:
            diffs.append(c)
        diffs.append(N("/" + want))
        prev = c
    encoding = (pikepdf.Dictionary(Type=N.Encoding, BaseEncoding=N.WinAnsiEncoding, Differences=pikepdf.Array(diffs))
                if diffs else N.WinAnsiEncoding)

    italic = "Italic" in stem
    flags = 32 | (64 if italic else 0) | (2 if "Serif" in stem else 0) | (1 if "Mono" in stem else 0)
    ff = pdf.make_stream(prog)
    ff.Length1 = len(prog)
    fd = pikepdf.Dictionary(
        Type=N.FontDescriptor, FontName=new_name, Flags=flags,
        FontBBox=[round(head.xMin * scale), round(head.yMin * scale), round(head.xMax * scale), round(head.yMax * scale)],
        ItalicAngle=float(post.italicAngle), Ascent=round(hhea.ascent * scale), Descent=round(hhea.descent * scale),
        CapHeight=round(getattr(os2, "sCapHeight", 0) * scale) or round(hhea.ascent * scale),
        StemV=120 if "Bold" in stem else 80, FontFile2=ff)
    widths = [round(width[c]) if c in width else 0 for c in range(first, last + 1)]
    for k in list(font.keys()):
        if k not in ("/Type", "/ToUnicode"):
            del font[k]
    font.Type = N.Font
    font.Subtype = N.TrueType
    font.BaseFont = new_name
    font.FirstChar = first
    font.LastChar = last
    font.Widths = pikepdf.Array(widths)
    font.Encoding = encoding
    font.FontDescriptor = pdf.make_indirect(fd)
    return font
