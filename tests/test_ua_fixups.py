"""Document-level PDF/UA-1 repairs (adapters/writer/ua_fixups.py) on hand-built structure trees."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

import pikepdf

from pdfa11y.adapters.writer import ua_fixups as U
from pdfa11y.ir.models import BBox, DocumentIR, Element, Role, SourceInfo

N = pikepdf.Name


def _ir() -> DocumentIR:
    src = SourceInfo(filename="x.pdf", sha256="0" * 64, size_bytes=1, pdf_version="1.7", page_count=1)
    return DocumentIR(ir_id="ir-test", source=src)


def _se(pdf, role: str, parent, kids=()):
    d = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N("/" + role), P=parent))
    if kids:
        d.K = pikepdf.Array(list(kids))
        for k in kids:
            k.P = d
    return d


def _tree(pdf, *kids):
    root = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructTreeRoot))
    doc = _se(pdf, "Document", root, kids)
    root.K = doc
    pdf.Root.StructTreeRoot = root
    return root, doc


def _kids(se):
    return U._kids_raw(se)


def test_nested_list_moved_into_lbody():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    inner = _se(pdf, "L", None, [_se(pdf, "LI", None, [_se(pdf, "LBody", None)])])
    li = _se(pdf, "LI", None, [_se(pdf, "Lbl", None), _se(pdf, "LBody", None), inner])
    root, _ = _tree(pdf, _se(pdf, "L", None, [li]))
    ch = defaultdict(int)
    U._fix_lists(pdf, root, U._Roles(root), ch)
    assert [str(k.S) for k in _kids(li)] == ["/Lbl", "/LBody"]
    body = _kids(li)[1]
    assert str(_kids(body)[-1].S) == "/L" and _kids(body)[-1].P.objgen == body.objgen
    assert ch["list_children_moved_into_lbody"] == 1


def _row(pdf, *cells):
    return _se(pdf, "TR", None, [_se(pdf, c, None) for c in cells])


def test_short_header_row_gets_colspan_and_scopes():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    head = _se(pdf, "THead", None, [_row(pdf, "TH", "TH")])
    body = _se(pdf, "TBody", None, [_row(pdf, "TH", "TD", "TD"), _row(pdf, "TH", "TD", "TD")])
    table = _se(pdf, "Table", None, [head, body])
    root, _ = _tree(pdf, table)
    ch = defaultdict(int)
    U._fix_tables(pdf, root, U._Roles(root), {}, ch)
    rows = U._rows_of(table, U._Roles(root))
    _, widths, _ = U._grid(rows, U._Roles(root))
    assert widths == [3, 3, 3]
    first_body_th = _kids(rows[1])[0]
    assert U._table_attr(_kids(rows[0])[0], "/Scope") == N.Column
    assert U._table_attr(first_body_th, "/Scope") == N.Row


def test_short_row_filled_by_geometry():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    full = _row(pdf, "TD", "TD", "TD")
    short = _row(pdf, "TD")
    table = _se(pdf, "Table", None, [full, short])
    root, _ = _tree(pdf, table)
    boxes = {}
    for i, c in enumerate(_kids(full)):
        boxes[c.objgen] = Element(id=f"f{i}", role=Role.TD, bbox=BBox(x0=100 * i, y0=0, x1=100 * i + 90, y1=10))
    boxes[_kids(short)[0].objgen] = Element(id="s", role=Role.TD, bbox=BBox(x0=200, y0=20, x1=290, y1=30))
    U._fix_tables(pdf, root, U._Roles(root), boxes, defaultdict(int))
    kids = _kids(short)
    assert len(kids) == 3 and kids[2].objgen in boxes  # two empty cells before the cell in column 3


def test_heading_gap_closed():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    hs = [_se(pdf, r, None) for r in ("H1", "H2", "H4", "H4", "H2")]
    root, _ = _tree(pdf, *hs)
    U._fix_headings(root, U._Roles(root), {}, _ir(), defaultdict(int))
    assert [str(h.S) for h in hs] == ["/H1", "/H2", "/H3", "/H3", "/H2"]


def test_oc_config_named():
    pdf = pikepdf.new()
    pdf.Root.OCProperties = pikepdf.Dictionary(OCGs=pikepdf.Array(), D=pikepdf.Dictionary(Order=pikepdf.Array(),
                                                                                         AS=pikepdf.Array()))
    ch = defaultdict(int)
    U._fix_oc_names(pdf, ch)
    assert str(pdf.Root.OCProperties.D.Name) == "Standard" and "/AS" not in pdf.Root.OCProperties.D


def test_notdef_removed_and_advance_kept():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    font = pikepdf.Dictionary(Type=N.Font, Subtype=N.Type0, BaseFont=N("/X"), Encoding=N("/Identity-H"),
                              DescendantFonts=[pikepdf.Dictionary(Type=N.Font, Subtype=N.CIDFontType2, DW=500)])
    page = pdf.pages[0]
    page.obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    page.obj.Contents = pdf.make_stream(b"BT /F1 10 Tf 2 Tc <0000000300240051> Tj ET")
    ch = defaultdict(int)
    U._fix_notdef(pdf, ch)
    ops = list(pikepdf.parse_content_stream(page))
    tj = [o for o in ops if str(o.operator) == "TJ"][0].operands[0]
    assert bytes(tj[1]) == b"\x00\x03\x00\x24\x00\x51"
    assert tj[0] == Decimal("-700") and ch["notdef_glyphs_removed"] == 1  # 500 + 2 * 1000 / 10


def test_figure_caption_grouped_and_lonely_caption_retagged():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    fig, cap1, cap2 = _se(pdf, "Figure", None), _se(pdf, "Caption", None), _se(pdf, "Caption", None)
    lonely = _se(pdf, "Caption", None)
    sect = _se(pdf, "Sect", None, [_se(pdf, "P", None), fig, cap1, cap2, _se(pdf, "P", None), lonely, _se(pdf, "P", None)])
    root, _ = _tree(pdf, sect)
    ch = defaultdict(int)
    U._fix_captions(pdf, root, U._Roles(root), {}, ch)
    kids = _kids(sect)
    assert [str(k.S) for k in kids] == ["/P", "/Sect", "/P", "/P", "/P"]
    grp = _kids(kids[1])
    assert grp[0].objgen == fig.objgen and str(grp[1].S) == "/Caption" and grp[1].P.objgen == kids[1].objgen
    assert [k.objgen for k in _kids(grp[1])] == [cap1.objgen, cap2.objgen] and str(cap1.S) == "/P"
    assert str(lonely.S) == "/P" and ch["captions_without_target_retagged_p"] == 1


def test_table_caption_moved_into_table():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    table, cap = _se(pdf, "Table", None, [_row(pdf, "TD")]), _se(pdf, "Caption", None)
    root, doc = _tree(pdf, _se(pdf, "P", None), cap, table, _se(pdf, "P", None))
    U._fix_captions(pdf, root, U._Roles(root), {}, defaultdict(int))
    assert [str(k.S) for k in _kids(doc)] == ["/P", "/Table", "/P"]
    assert _kids(table)[0].objgen == cap.objgen and cap.P.objgen == table.objgen


def test_root_children_moved_into_document_and_part_wrapped():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    link = _se(pdf, "Link", None)
    root, doc = _tree(pdf, _se(pdf, "P", None))
    root.K = pikepdf.Array([doc, link])
    U._fix_root(pdf, root, U._Roles(root), defaultdict(int))
    assert root.K.objgen == doc.objgen and _kids(doc)[-1].objgen == link.objgen and link.P.objgen == doc.objgen
    part = _se(pdf, "Part", None)
    root.K = part
    ch = defaultdict(int)
    U._fix_root(pdf, root, U._Roles(root), ch)
    assert str(root.K.S) == "/Document" and _kids(root.K)[0].objgen == part.objgen and ch["document_root_added"] == 1


def test_orphan_form_mcids_removed():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    form = pdf.make_stream(b"/P <</Lang (de-DE) /MCID 7>> BDC BT ET EMC /P <</MCID 8>> BDC EMC",
                           Type=N.XObject, Subtype=N.Form, BBox=[0, 0, 10, 10], StructParents=58)
    page = pdf.pages[0]
    page.obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Fm0=form))
    page.obj.Contents = pdf.make_stream(b"/Fm0 Do")
    root, _ = _tree(pdf, _se(pdf, "P", None))
    ch = defaultdict(int)
    U._strip_orphan_form_mcids(pdf, root, ch)
    data = form.read_bytes()
    assert b"/MCID" not in data and b"/Span" in data and b"/Lang" in data and b"BMC" in data
    assert "/StructParents" not in form and ch["orphan_form_mcids_removed"] == 2


def test_wingdings_pua_mapped_to_unicode():
    from pdfa11y.adapters.writer import tounicode as T
    pdf = pikepdf.new()
    cmap = (b"1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n2 beginbfchar\n<0085> <F0A3>\n<0086> <F0FF>\n"
            b"endbfchar\n")
    f = pdf.make_indirect(pikepdf.Dictionary(Type=N.Font, Subtype=N.Type0, BaseFont=N("/JSCIGA+Wingdings2"),
                                             ToUnicode=pdf.make_stream(cmap)))
    ch = defaultdict(int)
    T.repair_pua(pdf, _ir(), ch)
    m, width = T.parse_cmap(f.ToUnicode.read_bytes())
    assert width == 2 and m[0x85] == "☐" and m[0x86] == ""  # unknown code is kept and reported
    assert ch["pua_symbols_mapped_to_unicode"] == 1


def test_painting_without_path_removed():
    """ISO 32000-2 8.2 (PAC: operator "f" not allowed in this current state). WeasyPrint 68 writes "J j M f" and
    "... B" without a path (Test PDFs/test5.pdf). They paint nothing: removed, together with an Artifact sequence
    that contained only them. Valid paths, MCID sequences and pre-existing empty sequences stay."""
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(200, 200))
    content = (b"q 1 w 0 J 0 j 4 M f Q "                                   # empty fill at page level
               b"0 J 0 j 4 M /Artifact <</Type /Layout>> BDC B EMC "         # as in test5: Artifact holds only it
               b"/Artifact <</Type /Layout>> BDC 1 w f EMC "                 # Artifact keeps "1 w": not emptied
               b"/Artifact BMC EMC "                                         # already empty: not ours, kept
               b"/P <</MCID 0>> BDC f EMC "                                  # tagged sequence: operator removed only
               b"0 0 1 rg 10 10 50 50 re f "                                 # valid path: kept
               b"20 20 m 80 80 l S")
    pdf.pages[0].obj.Contents = pdf.make_stream(content)
    ir, changes = _ir(), defaultdict(int)
    U._fix_empty_paint(pdf, ir, changes)
    ops = [str(i.operator) for i in pikepdf.parse_content_stream(pdf.pages[0])]
    assert changes["empty_path_paint_removed"] == 4 and changes["empty_marked_content_removed"] == 1
    assert ops.count("f") == 1 and ops.count("S") == 1 and "B" not in ops
    assert ops.count("BMC") == 1 and ops.count("BDC") == 2  # pre-existing empty BMC, the "1 w" and MCID sequences
    assert any(d.rule == "writer.content.empty_path_paint" for d in ir.decisions)


def test_embedded_file_specs_get_f_and_uf():
    """PDF/UA-1 7.11-1 (PAC: "F" or "UF" key missing in file specification). GPT.pdf embeds sample_tone.wav with
    /F only. /UF is filled from /F; a direct file specification with /UF only gets an ASCII /F."""
    pdf = pikepdf.new()
    pdf.add_blank_page()
    data = pdf.make_stream(b"RIFF....WAVE", Type=pikepdf.Name.EmbeddedFile)
    fs1 = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Filespec, F=pikepdf.String("sample_tone.wav"),
                                               EF=pikepdf.Dictionary(F=data)))
    pdf.Root.Names = pikepdf.Dictionary(EmbeddedFiles=pikepdf.Dictionary(Names=[pikepdf.String("sample_tone.wav"), fs1]))
    fs2 = pikepdf.Dictionary(Type=pikepdf.Name.Filespec, UF=pikepdf.String("Übersicht.csv"), EF=pikepdf.Dictionary(F=data))
    pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.FileAttachment, Rect=[0, 0, 10, 10], FS=fs2))]))
    ir, changes = _ir(), defaultdict(int)
    U._fix_filespecs(pdf, ir, changes)
    assert str(fs1.UF) == "sample_tone.wav" and fs1.EF.UF.objgen == data.objgen
    a = pdf.pages[0].obj.Annots[0]
    assert str(a.FS.F) == "Ubersicht.csv" and str(a.FS.UF) == "Übersicht.csv"
    assert changes["filespec_uf_added"] == 1 and changes["filespec_f_added"] == 1
