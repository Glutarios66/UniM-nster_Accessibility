"""D59: a display equation drawn as outlines (one path per glyph) becomes a Figure, not one Layout artifact per glyph."""

from __future__ import annotations

from pdfa11y.adapters.structure.rule_based import RuleBasedStructure, RuleStructureParams, _Analyzer
from pdfa11y.ir.models import BBox, DocumentIR, GraphicKind, GraphicObject, Line, PageIR, Role, SourceInfo, TextSpan


def _ir(glyph_rows: list[tuple[float, float, int, float, float]]) -> DocumentIR:
    """One page with 11 pt body text above and below, and rows of paths (x0, y0, count, width, height) with 1 pt gaps."""
    src = SourceInfo(filename="0103.pdf", sha256="0" * 64, size_bytes=1, pdf_version="1.7", page_count=1)
    ir = DocumentIR(ir_id="t", source=src)
    page = PageIR(index=0, width=612, height=792, mediabox=(0, 0, 612, 792))
    ir.pages.append(page)
    for n, y0 in enumerate((300.0, 500.0)):
        s = TextSpan(id=f"s{n}", page=0, op_index=n, char_start=0, char_end=20, text="Body text of the page",
                     bbox=BBox(x0=57, y0=y0, x1=400, y1=y0 + 11), font_size=11.0)
        page.spans.append(s)
        page.lines.append(Line(id=f"l{n}", page=0, span_ids=[s.id], text=s.text, font_size=11.0, bbox=s.bbox))
    k = 0
    for x0, y0, count, w, h in glyph_rows:
        x = x0
        for _ in range(count):
            page.graphics.append(GraphicObject(id=f"g{k}", page=0, kind=GraphicKind.PATH, op_start=100 + 2 * k,
                                               op_end=101 + 2 * k, bbox=BBox(x0=x, y0=y0, x1=x + w, y1=y0 + h), fill=True))
            x += w + 1.0
            k += 1
    return ir


def _figures(ir: DocumentIR, **params) -> list[BBox]:
    a = _Analyzer(ir, None, RuleStructureParams(detect_tables=False, offpage_artifacts=False, **params), RuleBasedStructure())
    a.artifact_root = a.new_el(Role.DOCUMENT, None)
    return [f["bbox"] for f in a.detect_figures()[0] if f["rule"] == "rule:vector-glyph-run-figure"]


def test_equation_and_its_number_form_one_figure():
    # "v = k/r" (5 glyphs) and "(1)" (3 glyphs) 30 pt to the right, both glyph-sized, on one line
    figs = _figures(_ir([(57, 400, 5, 6, 8), (118, 400, 3, 4, 13)]))
    assert len(figs) == 1 and figs[0].x0 == 57 and figs[0].x1 >= 129


def test_switch_short_rows_large_shapes_and_bands_are_not_glyph_runs():
    assert _figures(_ir([(57, 400, 5, 6, 8), (118, 400, 3, 4, 13)]), vector_glyph_runs=False) == []
    assert _figures(_ir([(57, 400, 3, 6, 8)])) == []                      # three glyphs: fewer than 4 paths
    assert _figures(_ir([(57, 400, 6, 30, 30)])) == []                    # shapes larger than glyphs
    assert _figures(_ir([(57, 760, 6, 6, 8)])) == []                      # header band (page number, logo text)
    assert _figures(_ir([(57, 400, 6, 6, 8), (57, 430, 6, 6, 8)])) != []  # two separate equations stay separate
    assert len(_figures(_ir([(57, 400, 6, 6, 8), (57, 430, 6, 6, 8)]))) == 2
