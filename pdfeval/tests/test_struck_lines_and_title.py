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


# --- ADR-0025: PER-19-S1 nach Schweregrad ---------------------------------------------------------------------------

def _per19_items(engine, ctx, replies):
    from pdfeval.catalog import default_catalog
    from pdfeval.semantic.engine import ItemResult
    rule_ = next(r for r in default_catalog().rules if r.rule_id == "PER-19-S1")
    items = [ItemResult(f"page {i + 1}", i, None, "scored", median=float(s), scores=[s]) for i, s in enumerate(replies)]
    return engine._finish(rule_, (len(items), items), items)


def test_one_critical_page_fails_the_rule_despite_a_good_mean(tmp_path):
    from pdfeval.semantic.engine import SemanticEngine
    eng = SemanticEngine(None, {"pass_threshold": 0.75}, tmp_path, 1)
    out = _per19_items(eng, None, [4, 4, 1])  # mean 0.75 would pass; a wrong amount must not
    assert out.score == 0.75 and out.status == "fail" and out.critical_items == 1
    out = _per19_items(eng, None, [3, 3, 3])  # Minor only: points off, still passes
    assert out.status == "pass" and out.critical_items == 0
    out = _per19_items(eng, None, [3, 2, 3])  # one Major: below the threshold, but not critical
    assert out.status == "fail" and out.critical_items == 0


def test_critical_is_not_met_but_major_on_a_blocker_is_only_minor():
    from pdfeval.catalog import load_scoring
    from pdfeval.scoring import assess
    cfg = load_scoring()
    req = lambda rules: {"id": "PER-19", "blocker": True, "rules": rules}  # noqa: E731
    d_ok = {"test_type": "D", "status": "pass", "score": 1.0}
    assert assess(req([d_ok, {"test_type": "S", "status": "fail", "score": 0.67, "critical": False}]), cfg) == "minor"
    assert assess(req([d_ok, {"test_type": "S", "status": "fail", "score": 0.75, "critical": True}]), cfg) == "not_met"
    assert assess(req([{"test_type": "D", "status": "fail", "score": 0.99}]), cfg) == "not_met"  # D on a blocker: strict
    # a critical finding is serious for every requirement, not only for blockers
    other = {"id": "PER-02", "blocker": False,
             "rules": [{"test_type": "S", "status": "fail", "score": 0.7, "critical": True}]}
    assert assess(other, cfg) == "not_met"


def test_struck_lines_are_flagged_in_the_page_text(tmp_path):
    from pdfeval.catalog import load_scoring
    from pdfeval.checks.base import CheckContext
    from pdfeval.facts import extract
    from pdfeval.render import Renderer
    from pdfeval.semantic.inputs import BUILDERS
    pdf = _pdf(tmp_path / "contract.pdf")
    cfg = load_scoring()
    ctx = CheckContext(facts=extract(pdf), thresholds=cfg.thresholds, sampling=cfg.sampling, renderer=Renderer(pdf))
    data = BUILDERS["text_image"](ctx, {})[0].data
    flagged = [l for l in data.splitlines() if l.startswith("[im Bild durchgestrichen")]
    assert len(flagged) == 1 and LINES[2] in flagged[0] and "NICHT als gestrichen gekennzeichnet" in flagged[0]
