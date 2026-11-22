"""ADR-0023: struck-out lines are left out of the OCR comparison; ADR-0024: a title equal to the file name passes when
it is the visible main heading of page 1."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from conftest import rule

LINES = ("The tenant may keep small animals in the flat if the landlord agrees to it in",
         "writing before the animals move in and the neighbours are not disturbed.",
         "The tenant cleans the staircase every second week together with the others.",
         "Snow and ice on the pavement are cleared by the caretaker of the building.")


def _pdf(path: Path, title: str = "Rental agreement", heading: str = "Rental agreement") -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(title)
    c.setFont("Helvetica-Bold", 28)
    c.drawString(72, 760, heading)
    c.setFont("Helvetica", 11)
    y = 700
    for i, line in enumerate(LINES):
        c.drawString(72, y, line)
        w = c.stringWidth(line, "Helvetica", 11)
        if i == 2:  # struck out: a line through the x-height
            c.setLineWidth(0.9)
            c.line(72, y + 3.2, 72 + w, y + 3.2)
        if i == 3:  # underlined: below the baseline, no strike
            c.setLineWidth(0.9)
            c.line(72, y - 2.0, 72 + w, y - 2.0)
        y -= 18
    c.setFillGray(0.45)  # white text on a grey bar is no strike either
    c.rect(70, y - 4, 400, 16, fill=1, stroke=0)
    c.setFillGray(1)
    c.drawString(72, y, "Energy performance of the building and comparison values")
    c.save()
    return path


def test_struck_line_is_found_but_not_underline_or_bar(tmp_path):
    from pdfeval.checks.text import _struck_lines
    from pdfeval.facts import extract
    from pdfeval.render import Renderer
    pdf = _pdf(tmp_path / "contract.pdf")
    f = extract(pdf)
    struck = _struck_lines(SimpleNamespace(facts=f, renderer=Renderer(pdf)), 0)
    assert [f.pages[0].lines[i].text.strip() for i in struck] == [LINES[2]]


def test_title_equal_to_file_name_passes_only_as_main_heading(tmp_path):
    from pdfeval.runner import evaluate
    ok = _pdf(tmp_path / "Rental agreement.pdf")
    r = rule(evaluate(ok, use_verapdf=False), "OPE-04-D2")
    assert r.status == "pass" and "Hauptüberschrift" in r.findings[0].message
    bad = _pdf(tmp_path / "Lease.pdf", title="Lease", heading="Rental agreement")
    r = rule(evaluate(bad, use_verapdf=False), "OPE-04-D2")
    assert r.status == "fail" and "Dateiname" in r.findings[0].message
