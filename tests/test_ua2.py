"""PDF/UA-2 output for PDF 2.0 input (adapters/writer/ua2.py) and the P-Hn repair."""

from __future__ import annotations

from collections import defaultdict

import pikepdf

from pdfa11y.adapters.writer import ua2
from pdfa11y.adapters.writer import ua_fixups as U
from pdfa11y.ir.models import BBox, DocumentIR, Element, Role, SourceInfo

N = pikepdf.Name


def _ir(version="2.0") -> DocumentIR:
    src = SourceInfo(filename="x.pdf", sha256="0" * 64, size_bytes=1, pdf_version=version, page_count=1)
    return DocumentIR(ir_id="ir-test", source=src)


def _se(pdf, role, parent=None, kids=()):
    d = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N("/" + role), P=parent))
    if kids:
        d.K = pikepdf.Array(list(kids))
        for k in kids:
            if isinstance(k, pikepdf.Dictionary) and "/S" in k:
                k.P = d
    return d


def _tree(pdf, *kids):
    root = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructTreeRoot))
    doc = _se(pdf, "Document", root, kids)
    root.K = doc
    pdf.Root.StructTreeRoot = root
    return root, doc


def test_target_follows_pdf_version():
    assert ua2.target(_ir("2.0")) == "pdfua2" and ua2.target(_ir("1.7")) == "pdfua1"
    assert ua2.target(_ir("1.7"), "pdfua2") == "pdfua2"


def test_namespaces_rolemap_and_note():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    foot, toc = _se(pdf, "Footnote"), _se(pdf, "TOC")
    root, doc = _tree(pdf, foot, toc)
    root.RoleMap = pikepdf.Dictionary(Footnote=N.Note)
    ir = _ir()
    ua2._namespaces(pdf, root, ir, defaultdict(int))
    assert "/RoleMap" not in root and len(root.Namespaces) == 2
    assert str(foot.S) == "/FENote" and foot.A.NoteType == N.Footnote
    assert str(doc.NS.NS) == ua2.NS_PDF2 and str(toc.NS.NS) == ua2.NS_PDF17


def test_toci_content_wrapped_in_reference():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    link = _se(pdf, "Link")
    toci = _se(pdf, "TOCI", None, [0, link, _se(pdf, "P")])
    root, _ = _tree(pdf, _se(pdf, "TOC", None, [toci]))
    ua2._toci_content(pdf, root, defaultdict(int))
    kids = U._kids_raw(toci)
    assert [str(k.S) for k in kids] == ["/Reference", "/P"]
    assert link.P.objgen == kids[0].objgen and list(kids[0].K)[0] == 0


def test_link_gets_structure_destination_to_element_at_target():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.add_blank_page()
    h_top, p_low = _se(pdf, "H1"), _se(pdf, "P")
    root, _ = _tree(pdf, h_top, p_low)
    ir = _ir()
    ir.elements["h"] = Element(id="h", role=Role.H1, bbox=BBox(x0=50, y0=700, x1=300, y1=720), pages=[1], reading_order=1)
    ir.elements["p"] = Element(id="p", role=Role.P, bbox=BBox(x0=50, y0=400, x1=300, y1=500), pages=[1], reading_order=2)
    annot = pdf.make_indirect(pikepdf.Dictionary(Type=N.Annot, Subtype=N.Link, Rect=[0, 0, 10, 10],
                                                 Dest=pikepdf.Array([pdf.pages[1].obj, N.XYZ, 0, 510, None])))
    pdf.pages[0].obj.Annots = pikepdf.Array([annot])
    sd = ua2._Destinations(pdf, ir, {"h": h_top, "p": p_low})
    ch = defaultdict(int)
    ua2._structure_destinations(pdf, sd, ch)
    assert "/Dest" not in annot and annot.A.S == N.GoTo
    assert annot.A.SD[0].objgen == p_low.objgen and ch["structure_destinations_added"] == 1  # first element below y=510


def test_heading_moved_out_of_p():
    pdf = pikepdf.new()
    pdf.add_blank_page()
    h = _se(pdf, "H1")
    span = _se(pdf, "Span")
    p_only, p_mixed = _se(pdf, "P", None, [h]), _se(pdf, "P", None, [span, _se(pdf, "H2"), _se(pdf, "Span")])
    root, doc = _tree(pdf, p_only, p_mixed)
    ch = defaultdict(int)
    U._fix_heading_in_p(pdf, root, U._Roles(root), ch)
    assert [str(k.S) for k in U._kids_raw(doc)] == ["/H1", "/P", "/H2", "/P"]
    assert U._kids_raw(doc)[1].objgen == p_mixed.objgen and span.P.objgen == p_mixed.objgen
