"""D55: footnotes in documents without tags (baseline/hybrid): Note with Lbl, Link from the superscript mark with
/Ref in both directions, /ID on every Note (PDF/UA-1 7.9). A small-print numbered list without marks and without
superscript numbers stays a list or paragraph."""

from __future__ import annotations

from pathlib import Path

import pikepdf


def _pdf(path: Path, footnote: bool) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 760
    for line in ("The study counted restaurants of every size in the city centre and the suburbs,",
                 "including small eateries called carinderias, which serve ready-to-eat food from",
                 "large pots on display. Most of them use plastic containers for take-away meals."):
        c.setFont("Helvetica", 11)
        c.drawString(72, y, line)
        y -= 15
    if footnote:
        c.setFont("Helvetica", 11)
        c.drawString(72, y, "Plastic use was recorded per outlet")
        c.setFont("Helvetica", 6)
        c.drawString(72 + c.stringWidth("Plastic use was recorded per outlet", "Helvetica", 11) + 1, y + 4, "1")
        c.setFont("Helvetica", 11)
        c.drawString(260, y, " in the baseline survey of the project.")
        c.setFont("Helvetica", 5)
        c.drawString(72, 95, "1")
        c.setFont("Helvetica", 9)
        c.drawString(76, 92, "Outlets were counted twice, once in the dry and once in the rainy season.")
    else:
        c.setFont("Helvetica", 9)
        for i, txt in enumerate(("1. First small-print item of a numbered list", "2. Second small-print item")):
            c.drawString(72, 110 - 12 * i, txt)
    c.setFont("Helvetica", 14)
    c.drawString(40, 40, "18")
    c.save()
    return path


def _walk(se, out, depth=0):
    if depth > 40:
        return
    out.append(se)
    k = se.get("/K")
    for c in (list(k) if isinstance(k, pikepdf.Array) else [k]):
        if isinstance(c, pikepdf.Dictionary) and "/S" in c:
            _walk(c, out, depth + 1)


def test_footnote_becomes_note_with_label_link_ref_and_id(tmp_path, svc):
    rs = svc.process_file(_pdf(tmp_path / "fn.pdf", True), "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    with pikepdf.open(rs.output_pdf) as pdf:
        ses = []
        _walk(pdf.Root.StructTreeRoot, ses)
        notes = [s for s in ses if s.get("/S") == "/Note"]
        assert len(notes) == 1
        note = notes[0]
        kids = [k for k in (list(note.K) if isinstance(note.K, pikepdf.Array) else [note.K])
                if isinstance(k, pikepdf.Dictionary) and "/S" in k]
        assert [str(k.S) for k in kids][:1] == ["/Lbl"]
        assert "/ID" in note and str(note.ID) in pikepdf.NameTree(pdf.Root.StructTreeRoot.IDTree)
        links = [s for s in ses if s.get("/S") == "/Link" and "/Ref" in s]
        assert len(links) == 1 and links[0].Ref[0].objgen == note.objgen
        assert note.Ref[0].objgen == links[0].objgen


def test_small_print_numbered_list_without_marks_is_not_a_footnote(tmp_path, svc):
    rs = svc.process_file(_pdf(tmp_path / "list.pdf", False), "baseline", {"no_cache": True})
    with pikepdf.open(rs.output_pdf) as pdf:
        ses = []
        _walk(pdf.Root.StructTreeRoot, ses)
        assert not [s for s in ses if s.get("/S") == "/Note"]
