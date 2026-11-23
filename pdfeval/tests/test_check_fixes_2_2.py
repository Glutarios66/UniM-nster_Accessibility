"""ADR-0026 (catalogue 2.2.0): checker errors found in the batch of 2026-11-22 – link order over text columns (OPE-08),
table-of-contents pages (PER-08, PER-10), text on its own coloured area and open candidates resolved by PER-17-S1."""

from __future__ import annotations

from pathlib import Path

import pikepdf

from conftest import rule

LINE = "The merchants kept their accounts in long ledgers that survive in the city archive today"


def _two_columns(path: Path) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 9)
    for col_x in (60, 320):
        y = 760
        for _ in range(20):
            c.drawString(col_x, y, LINE[:52])
            y -= 12
    c.save()
    return path


def test_link_input_names_the_text_column(tmp_path):
    from pdfeval.facts import extract
    from pdfeval.semantic.inputs import _column_bounds
    cols = _column_bounds(extract(_two_columns(tmp_path / "cols.pdf")).pages[0])
    assert len(cols) == 2 and cols[0][1] < 320 < cols[1][1]


def _toc_only(src: Path, dst: Path) -> Path:
    """The minimal fixture with every P re-tagged as TOCI: a document that is only a table of contents."""
    with pikepdf.open(src) as pdf:
        stack = [pdf.Root.StructTreeRoot]
        while stack:
            se = stack.pop()
            if se.get("/S") == "/P":
                se.S = pikepdf.Name("/TOCI")
            k = se.get("/K")
            for c in (list(k) if isinstance(k, pikepdf.Array) else [k]):
                if isinstance(c, pikepdf.Dictionary) and "/S" in c:
                    stack.append(c)
        pdf.save(dst)
    return dst


def test_toc_text_needs_no_paragraph(docs, tmp_path):
    from pdfeval.runner import evaluate
    r = rule(evaluate(docs["minimal"], use_verapdf=False), "PER-10-D1")
    assert r.status == "pass"
    r = rule(evaluate(_toc_only(docs["minimal"], tmp_path / "toc.pdf"), use_verapdf=False), "PER-10-D1")
    assert r.status != "fail", [f.message for f in r.findings]


def _coloured(path: Path) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 10)
    y = 760
    for _ in range(30):
        c.drawString(60, y, LINE)
        y -= 14
    c.setFillColorRGB(0.1, 0.4, 0.6)
    c.rect(58, y - 4, 200, 16, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.drawString(60, y, "Central student advice")       # white on its own box: set off by the box
    c.setFillColorRGB(0.8, 0.1, 0.1)
    c.drawString(60, y - 30, "Deadline for enrolment")    # red on the white page: only colour
    c.save()
    return path


def test_text_on_its_own_coloured_area_is_not_colour_only(tmp_path):
    from pdfeval.catalog import load_scoring
    from pdfeval.checks.base import CheckContext
    from pdfeval.checks.text import color_only_candidates
    from pdfeval.facts import extract
    from pdfeval.render import Renderer
    pdf = _coloured(tmp_path / "boxes.pdf")
    cfg = load_scoring()
    ctx = CheckContext(facts=extract(pdf), thresholds=cfg.thresholds, sampling=cfg.sampling, renderer=Renderer(pdf))
    by_text = {f.evidence.split("'")[1] if f.status == "inconclusive" else f.evidence: f for f in color_only_candidates(ctx, None)}
    box = next(f for k, f in by_text.items() if k.startswith("Central"))
    red = next(f for k, f in by_text.items() if k.startswith("Deadline"))
    assert box.status == "pass" and "eigene Hintergrundfläche" in box.message
    assert red.status == "inconclusive"


def test_open_candidates_resolved_by_a_conclusive_semantic_rule():
    from pdfeval.catalog import default_catalog
    from pdfeval.runner import report_rows
    assert next(r for r in default_catalog().rules if r.rule_id == "PER-17-D1").resolved_by == "PER-17-S1"
    rep = {"requirements": [{"id": "PER-17", "tier": "core", "blocker": False, "report_only": False, "status": "pass",
                             "t_score": None, "s_score": 1.0, "applicable": True, "tested": True, "rules": [
                                 {"test_type": "D", "status": "inconclusive", "score": 1.0, "resolved_by": "PER-17-S1"},
                                 {"test_type": "S", "status": "pass", "score": 1.0}]}]}
    assert [x["test_type"] for x in report_rows(rep)[0]["rules"]] == ["S"]
