"""D51: content drawn completely outside the visible page area becomes an Artifact (rule_based)."""

from __future__ import annotations

from pdfa11y.ir.models import BBox, Role


def _layout_ir(fixtures_dir, tmp_path, name="report_figure.pdf"):
    from pdfa11y.infrastructure.settings import get_settings
    from pdfa11y.pipeline.context import StageContext
    from pdfa11y.pipeline.registry import get_adapter
    ctx = StageContext(run_id="t", work_dir=tmp_path, source_pdf=fixtures_dir / "pilot" / name, settings=get_settings())
    ir = None
    for n in ("pikepdf_parser", "pdfminer_grounded"):
        a = get_adapter(n)
        ir = a.run(ir, ctx, a.parse_params({})).ir
    return ir, ctx


def _shift_left(b: BBox, dx: float) -> BBox:
    return BBox(x0=b.x0 - dx, y0=b.y0, x1=b.x1 - dx, y1=b.y1)


def test_text_and_images_outside_the_page_become_artifacts(fixtures_dir, tmp_path):
    """Seen 2026-11-20 in a page cut out of a two-page spread: the other page's text and images lay at x < 0. They
    must not become paragraphs or Figures without alt text; partly visible content stays tagged."""
    from pdfa11y.pipeline.registry import get_adapter
    ir, ctx = _layout_ir(fixtures_dir, tmp_path)
    page = ir.pages[0]
    img = next(g for g in page.graphics if g.kind.value in ("image", "inline_image"))
    line = next(l for l in page.lines if 0.3 * page.height < l.bbox.y0 < 0.7 * page.height)   # body text
    off_ids = set(line.span_ids)
    dx = page.width + 50                                     # completely left of the page
    for s in page.spans:
        if s.id in off_ids:
            s.bbox = _shift_left(s.bbox, dx)
    line.bbox = _shift_left(line.bbox, dx)
    img.bbox = _shift_left(img.bbox, dx)
    a = get_adapter("rule_based")
    ir_on = a.run(ir.model_copy(deep=True), ctx, a.parse_params({})).ir
    arts = [e for e in ir_on.elements.values() if e.role == Role.ARTIFACT and e.artifact
            and "outside the visible page" in e.artifact.reason]
    assert len(arts) == 1
    refs = {r.ref_id for r in arts[0].content}
    assert off_ids <= refs and img.id in refs
    tagged = {r.ref_id for e in ir_on.elements.values() if e.role not in (Role.ARTIFACT, Role.DOCUMENT) for r in e.content}
    assert not (off_ids & tagged) and img.id not in tagged
    assert any(i.code == "structure.content_outside_page" for i in ir_on.issues)
    ir_off = a.run(ir.model_copy(deep=True), ctx, a.parse_params({"offpage_artifacts": False})).ir   # previous rule
    tagged_off = {r.ref_id for e in ir_off.elements.values() if e.role not in (Role.ARTIFACT, Role.DOCUMENT)
                  for r in e.content}
    assert off_ids <= tagged_off                             # before D51 the invisible text was tagged


def test_visible_box_follows_the_crop_box():
    from types import SimpleNamespace as NS
    from pdfa11y.adapters.structure.rule_based import _Analyzer as R
    p = NS(width=600, height=800, mediabox=(0, 0, 600, 800), cropbox=(50, 0, 600, 800), rotation=0)
    assert R.visible_box(p) == BBox(x0=50, y0=0, x1=600, y1=800)
    p.rotation = 90                                          # rotated pages: whole page (conservative)
    assert R.visible_box(p) == BBox(x0=0, y0=0, x1=600, y1=800)


def test_d54_chart_grid_is_not_a_table_but_a_sparse_text_table_is():
    """D54 (01030000000038.pdf): pdfplumber reads the gridlines and bars of a bar chart as a ruled table whose cells
    hold only the data labels. A sparse table with text in its cells stays a table."""
    from types import SimpleNamespace as NS
    from pdfa11y.adapters.structure.rule_based import _chart_like

    def grid(texts):
        return [{"spans": [NS(text=t)] if t else []} for t in texts]
    chart = ["18", "", "", "", "26", "", "45", "", "", "", "", "", "81", "", "", "51", "", "", "", "73"]   # 75 % empty
    assert _chart_like(grid(chart))
    template = ["Erste Spalten-Kopfzelle", "", "", "", "Erste Zeilen-Kopfzelle", "", "", "", "", "", "", "", "", "", ""]
    assert not _chart_like(grid(template))                 # text in the filled cells
    assert not _chart_like(grid(["1", "2", "3", "4", "", "", "", "", "", "", "", ""]))   # only 67 % empty
    assert not _chart_like(grid(["18", "", "26", ""]))      # too small to judge
