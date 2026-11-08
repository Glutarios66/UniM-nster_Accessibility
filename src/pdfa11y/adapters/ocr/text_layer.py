"""Invisible OCR text layer from recognised words (shared by the EasyOCR and PaddleOCR adapters).

Tesseract writes its own text-only PDF; EasyOCR and PaddleOCR only return text with a box. This module turns
(text, box) pairs into real, groundable PDF text:

* one embedded *glyphless* TrueType font (built with fontTools; every glyph is empty with a 500/1000 advance) as a
  Type0 / CIDFontType2 font, Identity-H, CIDToGIDMap -> glyph 1 for every CID, so no .notdef is ever drawn;
* the character code is the UTF-16 code unit, and the ToUnicode CMap maps it back 1:1 (PDF/UA 7.21.7);
* text render mode 3 (invisible), font size = box height, horizontal scaling (Tz) so the word fills its box width;
* a real space character follows every word (word breaks for content-based readers);
* the operators are appended in their own q/Q after the original content, the page appearance is unchanged.
"""

from __future__ import annotations

import io
import zlib
from dataclasses import dataclass
from functools import lru_cache

import pikepdf

FONT_KEY = "/OCRGlyphless"
ASCENT, DESCENT, ADVANCE = 800, -200, 500  # 1/1000 em; ascent - descent = 1 em -> char box = word box height


@dataclass
class Word:
    text: str
    x0: float  # absolute PDF user space of the (unrotated) page
    y0: float
    x1: float
    y1: float
    conf: float = 1.0  # 0..1


@lru_cache(maxsize=1)
def glyphless_ttf() -> bytes:
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    fb = FontBuilder(1000, isTTF=True)
    names = [".notdef", "blank"]
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({})
    empty = TTGlyphPen(None).glyph()
    fb.setupGlyf({n: empty for n in names})
    fb.setupHorizontalMetrics({n: (ADVANCE, 0) for n in names})
    fb.setupHorizontalHeader(ascent=ASCENT, descent=DESCENT)
    fb.setupNameTable({"familyName": "GlyphLessFont", "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=ASCENT, sTypoDescender=DESCENT, usWinAscent=ASCENT, usWinDescent=-DESCENT)
    fb.setupPost()
    buf = io.BytesIO()
    fb.save(buf)
    return buf.getvalue()


def _to_unicode_cmap() -> bytes:
    # one bfrange per high byte (src lo/hi may only differ in the last byte); surrogates excluded
    ranges = [f"<{h:02X}00> <{h:02X}FF> <{h:02X}00>" for h in range(256) if not 0xD8 <= h <= 0xDF]
    blocks = []
    for i in range(0, len(ranges), 100):
        chunk = ranges[i:i + 100]
        blocks.append(f"{len(chunk)} beginbfrange\n" + "\n".join(chunk) + "\nendbfrange")
    return ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
            "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
            "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n" + "\n".join(blocks) +
            "\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n").encode("ascii")


def glyphless_font(pdf: pikepdf.Pdf) -> pikepdf.Object:
    ttf = glyphless_ttf()
    ff = pdf.make_stream(ttf)
    ff.Length1 = len(ttf)
    descriptor = pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.FontDescriptor, FontName=pikepdf.Name("/GlyphLessFont"), Flags=4,
        FontBBox=[0, DESCENT, ADVANCE, ASCENT], ItalicAngle=0, Ascent=ASCENT, Descent=DESCENT, CapHeight=ASCENT,
        StemV=80, FontFile2=ff))
    gid_map = pdf.make_stream(zlib.compress(b"\x00\x01" * 65536), Filter=pikepdf.Name.FlateDecode)
    cid = pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.CIDFontType2, BaseFont=pikepdf.Name("/GlyphLessFont"),
        CIDSystemInfo=pikepdf.Dictionary(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"),
                                         Supplement=0),
        FontDescriptor=descriptor, DW=ADVANCE, CIDToGIDMap=gid_map))
    return pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type0, BaseFont=pikepdf.Name("/GlyphLessFont"),
        Encoding=pikepdf.Name("/Identity-H"), DescendantFonts=[cid], ToUnicode=pdf.make_stream(_to_unicode_cmap())))


def _encode(text: str) -> bytes:
    out = bytearray()
    for ch in text:
        cp = ord(ch)
        if cp < 0x20 or cp > 0xFFFF or 0xD800 <= cp <= 0xDFFF or cp in (0xFEFF, 0xFFFE):
            continue  # control characters, non-BMP, BOM: not representable / not allowed in ToUnicode
        out += cp.to_bytes(2, "big")
    return bytes(out)


def add_text_layer(pdf: pikepdf.Pdf, page_index: int, words: list[Word], font: pikepdf.Object) -> int:
    """Append the invisible words to the page; returns the number of words written."""
    page = pdf.pages[page_index]
    res = page.obj.get("/Resources")
    if res is None:
        page.obj.Resources = pikepdf.Dictionary()
        res = page.obj.Resources
    if "/Font" not in res:
        res.Font = pikepdf.Dictionary()
    res.Font[FONT_KEY] = font
    I = pikepdf.ContentStreamInstruction
    O = pikepdf.Operator
    ops = []
    n = 0
    for w in words:
        data = _encode(w.text.strip())
        h, wd = w.y1 - w.y0, w.x1 - w.x0
        if not data or h <= 0.5 or wd <= 0.5:
            continue
        fs = h
        tz = 100.0 * wd / (ADVANCE / 1000.0 * fs * (len(data) // 2))
        # a real space after every word: readers that use the content instead of the geometry (PDFBox/Tika, many
        # screen-reader back ends) would otherwise glue neighbouring words (ISO 32000-1 14.8.2.5); it lies just
        # right of the word box, so the box itself stays exact
        data += _encode(" ")
        ops += [I([], O("BT")), I([3], O("Tr")), I([pikepdf.Name(FONT_KEY), round(fs, 3)], O("Tf")),
                I([round(tz, 3)], O("Tz")),
                I([1, 0, 0, 1, round(w.x0, 3), round(w.y0 - DESCENT / 1000.0 * fs, 3)], O("Tm")),
                I([pikepdf.String(data)], O("Tj")), I([], O("ET"))]
        n += 1
    if n:
        orig = list(pikepdf.parse_content_stream(page))
        combined = [I([], O("q")), *orig, I([], O("Q")), I([], O("q")), *ops, I([], O("Q"))]
        page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(combined))
    return n
