"""PDF/UA-1 7.21.7-1: add a ToUnicode CMap to Identity-encoded TrueType CID fonts that have none.

Sources of the mapping, in order of reliability:

1. the ``cmap`` table of the embedded font program (exact);
2. real glyph names in the ``post`` table (Adobe Glyph List; exact);
3. the Macintosh standard glyph order (the first 258 glyphs of most TrueType fonts; subsets keep the glyph
   ids). This is a *hypothesis*: it is accepted only when OCR of the rendered glyphs agrees
   (character similarity >= ``MIN_OCR_AGREEMENT``). Otherwise nothing is written and an issue is raised.
"""

from __future__ import annotations

import difflib
import io
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import pikepdf

from pdfa11y.ir.models import DocumentIR, Severity

N = pikepdf.Name
MIN_OCR_AGREEMENT = 0.85
MIN_OCR_CHARS = 12
CID_RE = re.compile(r"\(cid:(\d+)\)")


def _candidates(pdf) -> list:
    out = []
    for o in pdf.objects:
        if not (isinstance(o, pikepdf.Dictionary) and o.get("/Type") == N.Font and o.get("/Subtype") == N.Type0):
            continue
        if "/ToUnicode" in o or o.get("/Encoding") not in (N("/Identity-H"), N("/Identity-V")):
            continue
        try:
            d = o.DescendantFonts[0]
        except Exception:
            continue
        c2g = d.get("/CIDToGIDMap")
        fd = d.get("/FontDescriptor")
        if d.get("/Subtype") != N.CIDFontType2 or (c2g is not None and c2g != N.Identity) or \
                not isinstance(fd, pikepdf.Dictionary) or "/FontFile2" not in fd:
            continue
        out.append(o)
    return out


def _mapping(data: bytes) -> tuple[dict[int, str], str]:
    from fontTools import agl
    from fontTools.ttLib import TTFont
    from fontTools.ttLib.standardGlyphOrder import standardGlyphOrder
    f = TTFont(io.BytesIO(data))
    order = f.getGlyphOrder()
    if "cmap" in f and f.getBestCmap():
        gid = {n: i for i, n in enumerate(order)}
        m: dict[int, str] = {}
        for u, n in sorted(f.getBestCmap().items()):
            m.setdefault(gid[n], chr(u))
        return m, "font_cmap"
    if "post" in f and not all(re.fullmatch(r"glyph\d+|\.notdef", n) for n in order):
        m = {i: agl.toUnicode(n) for i, n in enumerate(order) if n != ".notdef" and agl.toUnicode(n)}
        if m:
            return m, "post_glyph_names"
    glyf = f["glyf"] if "glyf" in f else None
    m = {}
    for i in range(1, min(len(order), len(standardGlyphOrder))):
        u = agl.toUnicode(standardGlyphOrder[i])
        if not u:
            continue
        if glyf is not None and not u.isspace() and getattr(glyf[order[i]], "numberOfContours", 0) == 0:
            continue  # no outline in this subset: never shown, never mapped
        m[i] = u
    return m, "mac_standard_order"


def _ocr_agreement(source_pdf: Path, ir: DocumentIR, font_name: str, mapping: dict[int, str]) -> Optional[float]:
    if shutil.which("tesseract") is None:
        return None
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(source_pdf))
    scale = 4.0
    expected, seen = [], []
    renders: dict[int, object] = {}
    for page in ir.pages:
        if page.layout_rotation:
            continue
        for ln in page.lines:
            ss = [page_span for page_span in (ir.span_index()[sid] for sid in ln.span_ids)]
            if not ss or not all(s.font_name.lstrip("/") == font_name and CID_RE.search(s.text) for s in ss):
                continue
            text = " ".join(CID_RE.sub(lambda m: mapping.get(int(m.group(1)), "□"), s.text) for s in ss)
            if page.index not in renders:
                renders[page.index] = doc[page.index].render(scale=scale).to_pil().convert("L")
            img = renders[page.index]
            b = ln.bbox
            pad = 2
            box = (max(0, int((b.x0 - pad) * scale)), max(0, int((page.height - b.y1 - pad) * scale)),
                   int((b.x1 + pad) * scale), int((page.height - b.y0 + pad) * scale))
            buf = io.BytesIO()
            img.crop(box).save(buf, format="PNG")
            try:
                r = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "7", "-l", "eng"], input=buf.getvalue(),
                                   capture_output=True, timeout=60)
            except Exception:
                continue
            expected.append(text)
            seen.append(r.stdout.decode("utf-8", "replace"))
            if sum(len(t) for t in expected) > 600:
                break
    norm = lambda t: re.sub(r"\s+", "", t).casefold()  # noqa: E731
    a, b = norm("".join(expected)), norm("".join(seen))
    if len(a) < MIN_OCR_CHARS:
        return None
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _cmap_stream(mapping: dict[int, str]) -> bytes:
    lines = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
             "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
             "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
             "1 begincodespacerange", "<0000> <FFFF>", "endcodespacerange"]
    items = sorted(mapping.items())
    for i in range(0, len(items), 100):
        chunk = items[i:i + 100]
        lines.append(f"{len(chunk)} beginbfchar")
        for cid, u in chunk:
            lines.append(f"<{cid:04X}> <{u.encode('utf-16-be').hex().upper()}>")
        lines.append("endbfchar")
    lines += ["endcmap", "CMapName currentdict /CMapResource defineresource pop", "end", "end"]
    return ("\n".join(lines) + "\n").encode("ascii")


def repair(pdf: pikepdf.Pdf, ir: DocumentIR, source_pdf: Optional[Path], changes: dict) -> None:
    for f in _candidates(pdf):
        name = str(f.get("/BaseFont", "")).lstrip("/")
        try:
            mapping, method = _mapping(f.DescendantFonts[0].FontDescriptor.FontFile2.read_bytes())
        except Exception as exc:
            ir.add_issue("write.tounicode_failed", f"{name}: font program unreadable ({exc})", Severity.ERROR,
                         stage="write", requirement_ids=["ROB-04"])
            continue
        score = None
        if method == "mac_standard_order":
            score = _ocr_agreement(source_pdf, ir, name, mapping) if source_pdf else None
            if score is None or score < MIN_OCR_AGREEMENT:
                ir.add_issue("write.tounicode_unverified",
                             f"{name}: no Unicode mapping in the font; the standard glyph-order hypothesis was not "
                             f"confirmed by OCR (agreement {score if score is not None else 'n/a'}) - not written",
                             Severity.ERROR, stage="write", requirement_ids=["ROB-04", "PER-03"])
                changes["tounicode_rejected"] += 1
                continue
        if not mapping:
            continue
        f.ToUnicode = pdf.make_stream(_cmap_stream(mapping))
        changes["tounicode_added"] += 1
        ir.add_decision(stage="write", rule="writer.font.tounicode", outcome="added",
                        reason=f"ToUnicode CMap derived from {method}" +
                               (f", OCR agreement {score:.2f}" if score is not None else ""),
                        features={"font": name, "method": method, "entries": len(mapping),
                                  "ocr_agreement": round(score, 3) if score is not None else None})


# ---------------------------------------------------------------------------
# simple fonts whose /Differences use names outside the Adobe Glyph List for New Fonts (e.g. /f_t, /uni00A0)
# ---------------------------------------------------------------------------


def _base_names(enc) -> Optional[list]:
    from fontTools.encodings.StandardEncoding import StandardEncoding
    from fontTools.encodings.MacRoman import MacRoman
    if enc == N.MacRomanEncoding:
        return list(MacRoman)
    if enc == N.WinAnsiEncoding:
        import codecs
        from fontTools import agl
        names = []
        for i in range(256):
            ch = bytes([i]).decode("cp1252", errors="ignore") if i >= 32 else ""
            names.append(agl.UV2AGL.get(ord(ch), ".notdef") if ch else ".notdef")
        _ = codecs
        return names
    if enc is None:
        return list(StandardEncoding)
    return None


def repair_simple(pdf: pikepdf.Pdf, ir: DocumentIR, changes: dict) -> None:
    from fontTools import agl
    for f in pdf.objects:
        if not (isinstance(f, pikepdf.Dictionary) and f.get("/Type") == N.Font
                and f.get("/Subtype") in (N.Type1, N.MMType1, N.TrueType) and "/ToUnicode" not in f):
            continue
        enc = f.get("/Encoding")
        if not isinstance(enc, pikepdf.Dictionary) or "/Differences" not in enc:
            continue
        names = _base_names(enc.get("/BaseEncoding"))
        if names is None:
            continue
        cur = 0
        for x in enc.Differences:
            if isinstance(x, pikepdf.Name):
                if 0 <= cur < 256:
                    names[cur] = str(x).lstrip("/")
                cur += 1
                continue
            try:
                cur = int(x)
            except Exception:
                continue
        nonstd = [n for n in names if n not in agl.AGL2UV and n != ".notdef" and n]
        if not nonstd:
            continue
        mapping = {}
        for code, n in enumerate(names):
            u = agl.toUnicode(n) if n and n != ".notdef" else ""
            if u:
                mapping[code] = u
        if not all(agl.toUnicode(n) for n in nonstd):
            ir.add_issue("write.tounicode_glyph_names", f"{f.get('/BaseFont')}: glyph names without Unicode meaning: "
                         f"{[n for n in nonstd if not agl.toUnicode(n)][:8]}", Severity.WARNING, stage="write",
                         requirement_ids=["ROB-04"])
        lines = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
                 "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
                 "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
                 "1 begincodespacerange", "<00> <FF>", "endcodespacerange"]
        items = sorted(mapping.items())
        for i in range(0, len(items), 100):
            chunk = items[i:i + 100]
            lines.append(f"{len(chunk)} beginbfchar")
            lines += [f"<{c:02X}> <{u.encode('utf-16-be').hex().upper()}>" for c, u in chunk]
            lines.append("endbfchar")
        lines += ["endcmap", "CMapName currentdict /CMapResource defineresource pop", "end", "end"]
        f.ToUnicode = pdf.make_stream(("\n".join(lines) + "\n").encode("ascii"))
        changes["tounicode_added_from_glyph_names"] += 1


# ---------------------------------------------------------------------------
# simple Type 1 fonts WITH a ToUnicode CMap that misses codes the font can show (PDF/UA-1 7.21.7-1, PAC "Character in a
# text object cannot be mapped to Unicode"). Example: pdfTeX writes a ToUnicode for wasy10 (wasysym) without the
# glyph /blacksmiley, because the name is not in the Adobe Glyph List (Test PDFs/test2.pdf, 2026-11-10).
# ---------------------------------------------------------------------------

# Glyph names of TeX symbol fonts that are not in the Adobe Glyph List, mapped only where the Unicode character name
# describes the same symbol (wasysym: \smiley, \blacksmiley, \frownie). Unknown names are reported, never guessed.
TEX_GLYPH_UNICODE: dict[str, str] = {
    "smiley": "☺",       # WHITE SMILING FACE
    "blacksmiley": "☻",  # BLACK SMILING FACE
    "frownie": "☹",      # WHITE FROWNING FACE
}


def _type1_builtin_encoding(font: pikepdf.Dictionary) -> dict[int, str]:
    """Code -> glyph name from the clear-text part of an embedded Type 1 program (``dup <code> /<name> put``)."""
    fd = font.get("/FontDescriptor")
    ff = fd.get("/FontFile") if isinstance(fd, pikepdf.Dictionary) else None
    if not isinstance(ff, pikepdf.Stream):
        return {}
    data = ff.read_bytes()
    n1 = int(ff.get("/Length1", len(data)))
    clear = data[:n1].decode("latin-1", "replace")
    if re.search(r"/Encoding\s+StandardEncoding\s+def", clear):
        from fontTools.encodings.StandardEncoding import StandardEncoding
        return {i: n for i, n in enumerate(StandardEncoding) if n != ".notdef"}
    return {int(c): n for c, n in re.findall(r"dup\s+(\d+)\s*/([^\s/]+)\s+put", clear) if 0 <= int(c) < 256}


def _simple_font_glyph_names(font: pikepdf.Dictionary) -> dict[int, str]:
    """Code -> glyph name of a simple font: base encoding (named or built-in) overlaid with /Differences."""
    enc = font.get("/Encoding")
    base_enc = enc.get("/BaseEncoding") if isinstance(enc, pikepdf.Dictionary) else enc
    names: dict[int, str] = {}
    if isinstance(base_enc, pikepdf.Name):
        lst = _base_names(base_enc)
        names = {i: n for i, n in enumerate(lst or []) if n and n != ".notdef"}
    elif font.get("/Subtype") in (N.Type1, N.MMType1):
        names = _type1_builtin_encoding(font)
    if isinstance(enc, pikepdf.Dictionary) and "/Differences" in enc:
        cur = 0
        for x in enc.Differences:
            if isinstance(x, pikepdf.Name):
                if 0 <= cur < 256:
                    names[cur] = str(x).lstrip("/")
                cur += 1
            else:
                try:
                    cur = int(x)
                except Exception:
                    continue
    return names


def _type1_glyphs(font: pikepdf.Dictionary) -> Optional[set[str]]:
    """Glyph names present in the embedded Type 1 program (CharStrings); None if there is no readable program.
    A subset contains only the glyphs it can paint, so this rules out codes whose base-encoding name has no glyph
    (e.g. StandardEncoding names in a MnSymbol subset)."""
    fd = font.get("/FontDescriptor")
    ff = fd.get("/FontFile") if isinstance(fd, pikepdf.Dictionary) else None
    ff3 = fd.get("/FontFile3") if isinstance(fd, pikepdf.Dictionary) else None
    if not isinstance(ff, pikepdf.Stream) and isinstance(ff3, pikepdf.Stream) and ff3.get("/Subtype") == N.Type1C:
        try:  # D63: CFF (Type1C) program, e.g. InDesign subsets (01030000000001.pdf)
            import io
            from fontTools.cffLib import CFFFontSet
            cff = CFFFontSet()
            cff.decompile(io.BytesIO(ff3.read_bytes()), None)
            return set(cff[cff.fontNames[0]].CharStrings.keys()) - {".notdef"}
        except Exception:
            return None
    if not isinstance(ff, pikepdf.Stream):
        return None
    try:
        from fontTools import t1Lib
        t1 = t1Lib.T1Font.__new__(t1Lib.T1Font)
        t1.data, t1.encoding = ff.read_bytes(), "ascii"
        t1.parse()
        return set(t1.font["CharStrings"].keys()) - {".notdef"}
    except Exception:
        return None


def _shown_codes(font: pikepdf.Dictionary) -> set[int]:
    """Codes FirstChar..LastChar with a non-zero width (the font can paint them)."""
    try:
        first = int(font.get("/FirstChar", 0))
        widths = [float(w) for w in font.get("/Widths") or []]
    except Exception:
        return set()
    return {first + i for i, w in enumerate(widths) if w}


def repair_incomplete(pdf: pikepdf.Pdf, ir: DocumentIR, changes: dict) -> None:
    from fontTools import agl
    for f in pdf.objects:
        if not (isinstance(f, pikepdf.Dictionary) and f.get("/Type") == N.Font
                and f.get("/Subtype") in (N.Type1, N.MMType1) and isinstance(f.get("/ToUnicode"), pikepdf.Stream)):
            continue
        try:
            mapping, width = parse_cmap(f.ToUnicode.read_bytes())
        except Exception:
            continue
        if width != 1:
            continue
        glyphs = _type1_glyphs(f)
        if not glyphs:
            continue  # without the font program the glyph behind a code cannot be confirmed: nothing is written
        names = _simple_font_glyph_names(f)
        # D63: an entry mapped to U+FFFD (replacement character, 01030000000001.pdf: /one.SP, /zero.ST, /two.SP) has
        # no meaning either and is completed like a missing one
        missing = sorted(c for c in _shown_codes(f) & set(names)
                         if (not mapping.get(c) or mapping.get(c) == "\ufffd") and names[c] in glyphs)
        if not missing:
            continue
        added, unknown = {}, []
        for c in missing:
            n = names[c]
            u = agl.toUnicode(n) or TEX_GLYPH_UNICODE.get(n, "")
            if u and not all(0xE000 <= ord(ch) <= 0xF8FF for ch in u):
                added[c] = u
            else:
                unknown.append(f"{c}:/{n}")
        base = str(f.get("/BaseFont", ""))
        if unknown:
            ir.add_issue("write.tounicode_incomplete", f"{base}: glyphs without a known Unicode value (ActualText "
                         f"needed): {unknown[:8]}", Severity.WARNING, stage="write", requirement_ids=["ROB-04", "PER-19"])
        if not added:
            continue
        mapping.update(added)
        f.ToUnicode = pdf.make_stream(_cmap_bytes(mapping, width))
        changes["tounicode_entries_completed"] += len(added)
        ir.add_decision(stage="write", rule="writer.font.tounicode_completed", outcome="added",
                        reason="ToUnicode CMap completed from the font's glyph names (Adobe Glyph List or the TeX "
                               "symbol table TEX_GLYPH_UNICODE)",
                        features={"font": base, "codes": {str(c): f"/{names[c]} -> U+{ord(u[0]):04X}" for c, u in added.items()}})


# ---------------------------------------------------------------------------
# PDF/UA-2 8.4.3 (PER-19): symbol fonts whose ToUnicode maps to the Private Use Area (U+F0xx = 0xF000 + code).
# Only well-documented glyphs of the Microsoft symbol fonts are mapped; anything else is reported, not guessed.
# ---------------------------------------------------------------------------

SYMBOL_FONT_UNICODE: dict[str, dict[int, str]] = {
    "wingdings": {0x4A: "☺", 0x6C: "●", 0x6E: "■", 0x6F: "□", 0x71: "❑", 0x76: "❖",
                  0xA7: "▪", 0xA8: "◻", 0xD8: "➢", 0xE8: "➔", 0xFB: "✗", 0xFC: "✓",
                  0xFD: "☒", 0xFE: "☑"},
    "wingdings2": {0x50: "✓", 0x52: "☑", 0x54: "☒", 0xA3: "☐"},
    "symbol": {0xB7: "•"},
}
_HEX = r"<([0-9A-Fa-f]+)>"


def _font_family(base: str) -> str:
    name = base.lstrip("/").split("+", 1)[-1]
    name = re.sub(r"-(Identity-[HV]|Regular|Normal)$", "", name, flags=re.I)
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _u(hexstr: str) -> str:
    b = bytes.fromhex(hexstr if len(hexstr) % 2 == 0 else "0" + hexstr)
    try:
        return b.decode("utf-16-be")
    except UnicodeDecodeError:
        return ""


def parse_cmap(data: bytes) -> tuple[dict[int, str], int]:
    """bfchar/bfrange entries of a ToUnicode CMap -> ({code: text}, code length in bytes)."""
    text = data.decode("latin-1")
    m: dict[int, str] = {}
    width = 0
    for block in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
        for src, dst in re.findall(_HEX + r"\s*" + _HEX, block):
            m[int(src, 16)] = _u(dst)
            width = max(width, (len(src) + 1) // 2)
    for block in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
        for a, b, rest in re.findall(_HEX + r"\s*" + _HEX + r"\s*(\[[^\]]*\]|<[0-9A-Fa-f]+>)", block):
            lo, hi = int(a, 16), int(b, 16)
            width = max(width, (len(a) + 1) // 2)
            if rest.startswith("["):
                for i, d in enumerate(re.findall(_HEX, rest)):
                    m[lo + i] = _u(d)
            else:
                start = _u(rest[1:-1])
                if start:
                    for i in range(hi - lo + 1):
                        m[lo + i] = start[:-1] + chr(ord(start[-1]) + i)
    return m, width or 1


def _cmap_bytes(mapping: dict[int, str], width: int) -> bytes:
    hi = "FF" * width
    lines = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
             "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
             "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
             "1 begincodespacerange", f"<{'00' * width}> <{hi}>", "endcodespacerange"]
    items = sorted(mapping.items())
    for i in range(0, len(items), 100):
        chunk = items[i:i + 100]
        lines.append(f"{len(chunk)} beginbfchar")
        lines += [f"<{c:0{2 * width}X}> <{u.encode('utf-16-be').hex().upper()}>" for c, u in chunk]
        lines.append("endbfchar")
    lines += ["endcmap", "CMapName currentdict /CMapResource defineresource pop", "end", "end"]
    return ("\n".join(lines) + "\n").encode("ascii")


def repair_pua(pdf: pikepdf.Pdf, ir: DocumentIR, changes: dict) -> None:
    for f in pdf.objects:
        if not (isinstance(f, pikepdf.Dictionary) and f.get("/Type") == N.Font and isinstance(f.get("/ToUnicode"), pikepdf.Stream)):
            continue
        try:
            mapping, width = parse_cmap(f.ToUnicode.read_bytes())
        except Exception:
            continue
        pua = {c: u for c, u in mapping.items() if u and all(0xE000 <= ord(ch) <= 0xF8FF for ch in u)}
        if not pua:
            continue
        dropped = False
        if f.get("/Subtype") == N.Type0 and 0 in pua:  # CID 0 = .notdef, never shown (see ua_fixups._fix_notdef)
            del pua[0], mapping[0]
            dropped = True
        if dropped and not pua:
            f.ToUnicode = pdf.make_stream(_cmap_bytes(mapping, width))
            changes["pua_notdef_entries_dropped"] += 1
            continue
        name = str(f.get("/BaseFont", ""))
        table = SYMBOL_FONT_UNICODE.get(_font_family(name), {})
        fixed, unknown = {}, []
        for c, u in pua.items():
            sym = table.get(ord(u[0]) - 0xF000) if len(u) == 1 and 0xF000 <= ord(u[0]) <= 0xF0FF else None
            if sym:
                fixed[c] = sym
            else:
                unknown.append(f"{c:X}->U+{ord(u[0]):04X}")
        if unknown:
            ir.add_issue("write.pua_unmapped", f"{name}: Private-Use values without a known Unicode equivalent "
                         f"(ActualText needed): {unknown[:8]}", Severity.WARNING, stage="write",
                         requirement_ids=["PER-19"])
        if not fixed:
            continue
        mapping.update(fixed)
        f.ToUnicode = pdf.make_stream(_cmap_bytes(mapping, width))
        changes["pua_symbols_mapped_to_unicode"] += len(fixed)
        ir.add_decision(stage="write", rule="writer.font.pua_symbols", outcome="mapped",
                        reason="Private-Use values of a symbol font replaced by the Unicode character of the glyph",
                        features={"font": name, "codes": {f"{c:X}": u for c, u in fixed.items()}})
