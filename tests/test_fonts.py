"""Writer font hygiene: incomplete CIDSets (PDF/UA-1 7.21.4.2) are removed, except under PDF/A-1."""

from __future__ import annotations

import pikepdf

from pdfa11y.adapters.writer.pikepdf_writer import _drop_cidsets
from pdfa11y.ir.models import DocumentIR, SourceInfo


def _ir() -> DocumentIR:
    src = SourceInfo(filename="x.pdf", sha256="0" * 64, size_bytes=1, pdf_version="1.7", page_count=1)
    return DocumentIR(ir_id="ir-test", source=src)


def _pdf(pdfa_part: str | None = None) -> pikepdf.Pdf:
    pdf = pikepdf.new()
    pdf.add_blank_page()
    fd = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.FontDescriptor, FontName=pikepdf.Name("/ABCDEF+Arial"),
                                              CIDSet=pdf.make_stream(b"\x80")))
    pdf.pages[0].obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type0, BaseFont=pikepdf.Name("/ABCDEF+Arial"),
        DescendantFonts=[pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.CIDFontType2,
                                            FontDescriptor=fd)])))
    if pdfa_part:
        with pdf.open_metadata(set_pikepdf_as_editor=False) as m:
            m["pdfaid:part"] = pdfa_part
    return pdf


def _has_cidset(pdf) -> bool:
    return any(isinstance(o, pikepdf.Dictionary) and "/CIDSet" in o for o in pdf.objects)


def test_cidset_removed():
    pdf, ir, rep = _pdf(), _ir(), {}
    _drop_cidsets(pdf, ir, rep)
    assert not _has_cidset(pdf) and rep["cidsets_removed"] == 1
    assert any(d.rule == "writer.font.drop_cidset" for d in ir.decisions)


def test_cidset_kept_for_pdfa1():
    pdf, ir, rep = _pdf("1"), _ir(), {}
    _drop_cidsets(pdf, ir, rep)
    assert _has_cidset(pdf) and rep["cidsets_kept_pdfa1"] == 1
    assert any(i.code == "write.cidset_kept_pdfa1" for i in ir.issues)


# --- incomplete ToUnicode of simple Type 1 fonts (PDF/UA-1 7.21.7-1; Test PDFs/test2.pdf, wasy10 /blacksmiley) ----

def _type1_font(pdf, to_unicode: bytes, clear_text: bytes, first: int, widths: list, differences=None):
    ff = pdf.make_stream(clear_text + b"\n" + b"\x00" * 16)
    ff.Length1, ff.Length2, ff.Length3 = len(clear_text) + 1, 16, 0
    fd = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.FontDescriptor, FontName=pikepdf.Name("/OFXRDF+wasy10"),
                                              FontFile=ff))
    f = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name("/OFXRDF+wasy10"),
                           FirstChar=first, LastChar=first + len(widths) - 1, Widths=widths, FontDescriptor=fd,
                           ToUnicode=pdf.make_stream(to_unicode))
    if differences is not None:
        f.Encoding = pikepdf.Dictionary(Type=pikepdf.Name.Encoding, Differences=differences)
    return pdf.make_indirect(f)


TU_EURO = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap 1 begincodespacerange <00> <FF> "
           b"endcodespacerange 1 beginbfchar <4E> <20AC> endbfchar endcmap end end")
BUILTIN = b"%!PS-AdobeFont-1.0: WASY10\n/Encoding 256 array\ndup 45 /blacksmiley put\ndup 46 /quotedbl put\ndup 78 /Euro put\nreadonly def"


def _run(monkeypatch, glyphs, **kw):
    from pdfa11y.adapters.writer import tounicode
    from collections import defaultdict
    monkeypatch.setattr(tounicode, "_type1_glyphs", lambda f: glyphs)
    pdf, ir, changes = pikepdf.new(), _ir(), defaultdict(int)
    f = _type1_font(pdf, TU_EURO, BUILTIN, 45, [805.6, 805.6] + [0] * 32 + [722.2], **kw)
    tounicode.repair_incomplete(pdf, ir, changes)
    mapping, _ = tounicode.parse_cmap(f.ToUnicode.read_bytes())
    return mapping, ir, changes


def test_incomplete_tounicode_completed_from_builtin_encoding(monkeypatch):
    """wasy10 from pdfTeX: ToUnicode has the Euro but not code 45 /blacksmiley (not in the Adobe Glyph List)."""
    mapping, ir, changes = _run(monkeypatch, {"blacksmiley", "Euro"})
    assert mapping[45] == "☻" and mapping[0x4E] == "€" and changes["tounicode_entries_completed"] == 1
    assert any(d.rule == "writer.font.tounicode_completed" for d in ir.decisions)


def test_incomplete_tounicode_skips_names_without_glyph(monkeypatch):
    """Regression (MnSymbol subset): a base-encoding name whose glyph is not in the program must not be mapped."""
    mapping, _, changes = _run(monkeypatch, {"Euro", "blacksmiley"})
    assert 46 not in mapping  # /quotedbl is in the encoding but not among the program's glyphs
    mapping, _, changes = _run(monkeypatch, None)
    assert 45 not in mapping and not changes["tounicode_entries_completed"]  # no readable program: nothing written


def test_incomplete_tounicode_unknown_name_reported(monkeypatch):
    mapping, ir, changes = _run(monkeypatch, {"Euro", "frog"}, differences=[45, pikepdf.Name("/frog")])
    assert 45 not in mapping and any(i.code == "write.tounicode_incomplete" for i in ir.issues)


# --- non-embedded standard fonts -> Liberation substitute (PDF/UA-1 7.21.4.1; D30; Test Files/GPT.pdf) ----------

N = pikepdf.Name


def _std_font(pdf, base: str, encoding=None):
    f = pikepdf.Dictionary(Type=N.Font, Subtype=N.Type1, BaseFont=N("/" + base))
    if encoding is not None:
        f.Encoding = encoding
    return pdf.make_indirect(f)


def _page_with_text(pdf, font, text: bytes):
    pdf.add_blank_page(page_size=(595, 842))
    page = pdf.pages[-1]
    page.obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    page.obj.Contents = pdf.make_stream(b"BT /F1 12 Tf 72 700 Td (" + text + b") Tj ET")


def test_standard_font_in_form_appearance_gets_liberation():
    """GPT.pdf case: a choice field shows its value in Helvetica (custom /Differences, no /BaseEncoding); the same
    font object is the AcroForm default font."""
    from pdfa11y.adapters.writer.ua_fixups import _embed_missing_fonts
    pdf = pikepdf.new()
    helv = _std_font(pdf, "Helvetica", pikepdf.Dictionary(Type=N.Encoding, Differences=[24, N.breve, 39, N.quotesingle,
                                                                                         96, N.grave]))
    pdf.add_blank_page(page_size=(595, 842))
    ap = pdf.make_stream(b"/Tx BMC q BT /Helv 9 Tf 4 14 Td (Digital PDF) Tj ET Q EMC",
                         Type=N.XObject, Subtype=N.Form, BBox=[0, 0, 280, 25],
                         Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(Helv=helv)))
    widget = pdf.make_indirect(pikepdf.Dictionary(Type=N.Annot, Subtype=N.Widget, FT=N.Ch, T=pikepdf.String("t"),
                                                  Rect=[245, 572, 525, 597], AP=pikepdf.Dictionary(N=ap)))
    pdf.pages[0].obj.Annots = pikepdf.Array([widget])
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=[widget], DA=pikepdf.String("/Helv 0 Tf 0 g"),
                                           DR=pikepdf.Dictionary(Font=pikepdf.Dictionary(Helv=helv)))
    from collections import defaultdict
    ir, changes = _ir(), defaultdict(int)
    _embed_missing_fonts(pdf, ir, changes)
    assert changes["fonts_embedded_substitute"] == 1 and not changes["fonts_not_embeddable"]
    f = pdf.pages[0].obj.Annots[0].AP.N.Resources.Font.Helv
    assert f.Subtype == N.TrueType and str(f.BaseFont).endswith("+LiberationSans") and "/FontFile2" in f.FontDescriptor
    assert f.Widths[ord("D") - int(f.FirstChar)] == 722 and f.Widths[ord("i") - int(f.FirstChar)] == 222  # Helvetica
    dr = pdf.Root.AcroForm.DR.Font.Helv  # the form default font is a separate object and stays as it was
    assert dr.Subtype == N.Type1 and str(dr.BaseFont) == "/Helvetica" and "/FontDescriptor" not in dr
    d = next(x for x in ir.decisions if x.rule == "writer.font.substitute")
    assert d.outcome == "LiberationSans-Regular" and d.features["form_default_font_kept"] is True


def test_standard_font_with_a_differing_width_is_not_substituted():
    """Liberation Sans is not metric-compatible with Helvetica for plusminus: the font stays and is reported."""
    from collections import defaultdict

    from pdfa11y.adapters.writer.ua_fixups import _embed_missing_fonts
    pdf = pikepdf.new()
    _page_with_text(pdf, _std_font(pdf, "Helvetica", N.WinAnsiEncoding), b"\xb15 mm")
    ir, changes = _ir(), defaultdict(int)
    _embed_missing_fonts(pdf, ir, changes)
    f = pdf.pages[0].obj.Resources.Font.F1
    assert f.Subtype == N.Type1 and "/FontDescriptor" not in f
    assert changes["fonts_not_embeddable"] == 1
    assert any(i.code == "write.font_not_embedded" and "advance width of U+00B1" in i.message for i in ir.issues)


def test_standard_encoding_of_a_standard_font_is_kept():
    """Times-Roman without /Encoding uses StandardEncoding: code 39 is quoteright (WinAnsi: quotesingle); the
    substitute's encoding must keep that, via /Differences on a WinAnsi base."""
    from collections import defaultdict

    from pdfa11y.adapters.writer.ua_fixups import _embed_missing_fonts
    pdf = pikepdf.new()
    _page_with_text(pdf, _std_font(pdf, "Times-Roman"), b"It's")
    ir, changes = _ir(), defaultdict(int)
    _embed_missing_fonts(pdf, ir, changes)
    f = pdf.pages[0].obj.Resources.Font.F1
    assert f.Subtype == N.TrueType and str(f.BaseFont).endswith("+LiberationSerif")
    assert f.Encoding.BaseEncoding == N.WinAnsiEncoding
    diffs = list(f.Encoding.Differences)
    assert diffs[diffs.index(39) + 1] == N.quoteright
    assert f.Widths[39 - int(f.FirstChar)] == 333
