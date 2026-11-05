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
