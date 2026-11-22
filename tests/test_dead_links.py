"""D67: links whose internal destination is not in the document (excerpts of books) are led to the figure their text
names if it is here, otherwise removed; their text stays in the paragraph."""

from __future__ import annotations

from pathlib import Path

import pikepdf


def _pdf(path: Path) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 11)
    lines = ("The shops sold coffee, tea and spices from the whole region (fig. 4.2), and the",
             "merchants kept their accounts in long ledgers (Smith, 1974) that survive today.",
             "Their customers came from the city and from the villages around the harbour.")
    y = 760
    for line in lines:
        c.drawString(72, y, line)
        y -= 15
    c.rect(72, 420, 300, 200, fill=1)
    c.drawString(72, 400, "Figure 4.2 A coffee house in the harbour district.")
    c.save()
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        def link(rect, dest):
            return pdf.make_indirect(pikepdf.Dictionary(
                Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link, Border=[0, 0, 0], Rect=rect,
                A=pikepdf.Dictionary(S=pikepdf.Name.GoTo, D=pikepdf.String(dest))))
        fig = c.stringWidth("The shops sold coffee, tea and spices from the whole region (", "Helvetica", 11) + 72
        cite = c.stringWidth("merchants kept their accounts in long ledgers (", "Helvetica", 11) + 72
        a1 = link([fig, 757, fig + 40, 771], "Ch04.indd:Anchor 2:7")
        a2 = link([cite, 742, cite + 62, 756], "Ch04.indd:Anchor 9:1")
        page.obj.Annots = pdf.make_indirect(pikepdf.Array([a1, a2]))
        pdf.save(path)
    return path


def _walk(se, out, depth=0):
    if depth > 40:
        return
    out.append(se)
    k = se.get("/K")
    for c in (list(k) if isinstance(k, pikepdf.Array) else [k]):
        if isinstance(c, pikepdf.Dictionary) and "/S" in c:
            _walk(c, out, depth + 1)


def test_dead_links_are_retargeted_or_removed(tmp_path, svc):
    rs = svc.process_file(_pdf(tmp_path / "excerpt.pdf"), "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    with pikepdf.open(rs.output_pdf) as pdf:
        annots = list(pdf.pages[0].obj.get("/Annots") or [])
        assert len(annots) == 1  # "(Smith, 1974)" led to the full bibliography: removed
        d = annots[0].A.D
        assert isinstance(d, pikepdf.Array) and d[0].objgen == pdf.pages[0].obj.objgen  # "fig. 4.2": to Figure 4.2
        ses = []
        _walk(pdf.Root.StructTreeRoot, ses)
        links = [s for s in ses if s.get("/S") == "/Link"]
        assert len(links) == 1
    ir = (rs.run_dir / "ir.json").read_text()
    assert "nav.dead_link.remove" in ir and "nav.dead_link.retarget" in ir
