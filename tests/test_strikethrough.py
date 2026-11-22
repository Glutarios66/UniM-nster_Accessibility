"""D74: struck-out text gets a Span with TextDecorationType LineThrough and an ActualText that names the strike;
underlines, white text on a bar and long bold words are not taken for strikes. List numbering from all labels."""

from __future__ import annotations

from pathlib import Path

import pikepdf

from pdfa11y.adapters.structure.rule_based import list_numbering

LINES = ("The tenant may keep small animals in the flat if the landlord agrees to it in writing.",
         "The tenant cleans the staircase every second week together with the other tenants.",
         "Snow and ice on the pavement are cleared by the caretaker of the building in winter.")


def _pdf(path: Path) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 11)
    y = 760
    for i, line in enumerate(LINES):
        c.drawString(72, y, line)
        w = c.stringWidth(line, "Helvetica", 11)
        c.setLineWidth(0.9)
        if i == 1:  # struck from "cleans" to the end
            x = 72 + c.stringWidth("The tenant ", "Helvetica", 11)
            c.line(x, y + 3.2, 72 + w, y + 3.2)
        if i == 2:  # underlined
            c.line(72, y - 2.0, 72 + w, y - 2.0)
        y -= 40
    c.setFont("Helvetica-Bold", 11)
    c.drawString(72, y, "Gewerberaummietvertragsbedingungen des Landesverbandes")
    c.setFillGray(0.45)
    c.rect(70, y - 44, 400, 16, fill=1, stroke=0)
    c.setFillGray(1)
    c.setFont("Helvetica", 11)
    c.drawString(72, y - 40, "Energy performance of the building and comparison values")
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


def test_struck_words_get_a_span_with_line_through(tmp_path, svc):
    rs = svc.process_file(_pdf(tmp_path / "rules.pdf"), "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    with pikepdf.open(rs.output_pdf) as pdf:
        ses: list = []
        _walk(pdf.Root.StructTreeRoot, ses)
        struck = []
        for se in ses:
            a = se.get("/A")
            for d in (list(a) if isinstance(a, pikepdf.Array) else [a] if a is not None else []):
                if isinstance(d, pikepdf.Dictionary) and d.get("/TextDecorationType") == "/LineThrough":
                    struck.append(se)
        assert len(struck) == 1 and struck[0].get("/S") == "/Span"
        at = str(struck[0].get("/ActualText"))
        assert at.startswith("Struck out: cleans the staircase") and at.endswith("(end of struck-out text)")
        assert "The tenant" not in at
    ir = (rs.run_dir / "ir.json").read_text()
    assert "strikethrough.marked" in ir


def test_list_numbering_from_all_labels():
    assert list_numbering(["c.", "d."], "LowerRoman") == "LowerAlpha"
    assert list_numbering(["i."], "LowerRoman") == "LowerAlpha"
    assert list_numbering(["C."], "UpperRoman") == "UpperAlpha"
    assert list_numbering(["i.", "ii.", "iii."], "LowerRoman") == "LowerRoman"
    assert list_numbering(["(iv)", "(v)"], "LowerRoman") == "LowerRoman"
    assert list_numbering(["1.", "2."], "Decimal") == "Decimal"
    assert list_numbering(["C.", "4.", "5."], "UpperRoman") == "Decimal"  # two levels taken for one list
