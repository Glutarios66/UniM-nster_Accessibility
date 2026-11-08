"""Footnotes (adapters/writer/footnotes.py): isolate one text operator into its own marked-content sequence."""

from __future__ import annotations

import pikepdf

from pdfa11y.adapters.writer import footnotes as F
from pdfa11y.ir.models import BBox, DocumentIR, PageIR, SourceInfo, TextSpan

N = pikepdf.Name
CONTENT = b"/P <</MCID 0>> BDC BT /F1 6 Tf 0 0 Td (1) Tj /F1 10 Tf (Note text) Tj ET EMC"


def _setup():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    page = pdf.pages[0]
    page.obj.Contents = pdf.make_stream(CONTENT)
    p_se = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.P, K=0, Pg=page.obj))
    root = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructTreeRoot, K=p_se,
                                                ParentTree=pikepdf.Dictionary(Nums=[0, pikepdf.Array([p_se])])))
    p_se.P = root
    page.obj.StructParents = 0
    pdf.Root.StructTreeRoot = root
    src = SourceInfo(filename="x.pdf", sha256="0" * 64, size_bytes=1, pdf_version="1.7", page_count=1)
    ir = DocumentIR(ir_id="t", source=src)
    bb = BBox(x0=0, y0=0, x1=5, y1=6)
    ir.pages.append(PageIR(index=0, width=612, height=792, mediabox=(0, 0, 612, 792), spans=[
        TextSpan(id="s0", page=0, op_index=4, char_start=0, char_end=1, text="1", bbox=bb, font_size=6, existing_mcid=0),
        TextSpan(id="s1", page=0, op_index=6, char_start=0, char_end=9, text="Note text", bbox=bb, font_size=10,
                 existing_mcid=0)]))
    return pdf, ir, p_se


def test_isolate_label_inside_text_object():
    pdf, ir, p_se = _setup()
    pages = F._Pages(pdf, pdf.Root.StructTreeRoot)
    segs = F._isolate(pages, ir, ir.pages[0].spans[0], "Lbl")
    assert segs == [(1, True), (0, False)]  # label first (new MCID 1), the rest keeps MCID 0
    assert F._apply_segments(pages, 0, p_se, segs, None)
    F._commit(pages, 0)
    pages.write()
    ops = [str(o.operator) for o in pikepdf.parse_content_stream(pdf.pages[0])]
    # no marked-content sequence crosses BT/ET; the label has its own sequence
    assert ops[:2] == ["BT", "Tf"] and ops.count("BDC") == 2 and ops.count("EMC") == 2
    assert ops.index("BDC") > ops.index("BT") and ops[-1] == "ET"
    arr = pdf.Root.StructTreeRoot.ParentTree.Nums[1]
    assert len(arr) == 2 and arr[0].objgen == p_se.objgen


def test_isolate_refuses_operator_with_other_text():
    pdf, ir, _ = _setup()
    ir.pages[0].spans.append(TextSpan(id="s2", page=0, op_index=4, char_start=1, char_end=2, text="x",
                                      bbox=BBox(x0=0, y0=0, x1=1, y1=1), existing_mcid=0))
    assert F._isolate(F._Pages(pdf, pdf.Root.StructTreeRoot), ir, ir.pages[0].spans[0], "Lbl") is None


def test_marked_content_never_inside_a_path_object():
    """PAC aborts with 'Operator BDC not allowed in this current state' (regression: footnote isolation opened the
    new sequence at the 'n' of a clip path 're W* n')."""
    import pikepdf
    from pdfa11y.adapters.writer.content_tagger import marked_content_state_errors
    I, O = pikepdf.ContentStreamInstruction, pikepdf.Operator
    bad = [I([], O("q")), I([0, 0, 10, 10], O("re")), I([], O("W*")),
           I([pikepdf.Name.P, pikepdf.Dictionary(MCID=1)], O("BDC")), I([], O("n")), I([], O("EMC")), I([], O("Q"))]
    good = [I([], O("q")), I([0, 0, 10, 10], O("re")), I([], O("W*")), I([], O("n")),
            I([pikepdf.Name.P, pikepdf.Dictionary(MCID=1)], O("BDC")), I([], O("EMC")), I([], O("Q"))]
    assert marked_content_state_errors(bad) == ["op 3: BDC inside a path object"]
    assert marked_content_state_errors(good) == []
