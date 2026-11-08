"""Region-based structure (adapters/structure/regions.py, external.py) and the GPT/Gemini providers - no external tools needed."""

from __future__ import annotations

import pytest

from pdfa11y.adapters.structure import external as X
from pdfa11y.adapters.structure.regions import Region, RegionParams, build_from_regions
from pdfa11y.ir.models import BBox, Provenance, Role


def _ir_after_layout(pdf, tmp_path):
    from pdfa11y.infrastructure.settings import get_settings
    from pdfa11y.pipeline.context import StageContext
    from pdfa11y.pipeline.registry import get_adapter
    ctx = StageContext(run_id="t", work_dir=tmp_path, source_pdf=pdf, settings=get_settings())
    ir = None
    for name in ("pikepdf_parser", "pdfminer_grounded"):
        a = get_adapter(name)
        ir = a.run(ir, ctx, a.parse_params({})).ir
    return ir, ctx


def _texts(ir, role):
    return [e.text for e in ir.elements.values() if e.role == role]


def test_regions_grounded_and_failed_page_falls_back_to_rules(fixtures_dir, tmp_path):
    ir, ctx = _ir_after_layout(fixtures_dir / "pilot" / "german.pdf", tmp_path)
    p0 = ir.pages[0]
    first = max(p0.lines, key=lambda ln: ln.bbox.y1)  # top line of page 1
    rest = BBox.union_all([ln.bbox for ln in p0.lines if ln.id != first.id])
    regions = {0: [Region(role="title", bbox=first.bbox, text=first.text),
                   Region(role="heading", bbox=rest, text="Completely invented heading", level=2),  # not grounded
                   Region(role="paragraph", bbox=rest, text="")]}
    for p in ir.pages[1:]:
        regions[p.index] = None  # detector failed -> rules
    n_spans = sum(len(p.spans) for p in ir.pages)
    stats = build_from_regions(ir, ctx, regions, RegionParams(adapter="test"), Provenance(stage="structure", adapter="test"))
    assert stats["rejected_unaligned"] == 1 and stats["pages_fallback_rules"] == len(ir.pages) - 1
    assert any(first.text.split()[0] in t for t in _texts(ir, Role.H1))
    assert not any("invented" in t for e in ir.elements.values() for t in [e.text])
    covered = {r.ref_id for e in ir.elements.values() for r in e.content if r.kind == "span"}
    assert len(covered) == n_spans  # no text lost
    if len(ir.pages) > 1:
        assert any(i.code == "structure.region_page_fallback" for i in ir.issues)


def test_opendataloader_json_to_regions():
    data = {"kids": [
        {"type": "heading", "level": "Doctitle", "heading level": 1, "page number": 1, "bounding box": [72, 700, 540, 730],
         "content": "Titel"},
        {"type": "paragraph", "page number": 1, "bounding box": [72, 600, 540, 690], "content": "Absatz"},
        {"type": "list", "id": 7, "page number": 1, "bounding box": [72, 400, 540, 590], "list items": [
            {"type": "list item", "page number": 1, "bounding box": [72, 500, 540, 590], "content": "a"},
            {"type": "list item", "page number": 1, "bounding box": [72, 400, 540, 490], "content": "b"}]},
        {"type": "image", "page number": 2, "bounding box": [72, 100, 300, 300], "alt_source": "missing"}]}
    r = X.odl_regions(data, 2)
    assert [x.role for x in r[0]] == ["title", "paragraph", "list_item", "list_item"]
    assert r[0][2].group == r[0][3].group == "odl-list-7" and r[1][0].role == "figure" and r[1][0].alt == ""


def test_unordered_detections_get_column_order():
    def reg(x0, y0, x1, y1, t):
        return Region(role="paragraph", bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y1), text=t)
    regs = [reg(320, 500, 560, 700, "right-top"), reg(40, 100, 280, 480, "left-bottom"),
            reg(40, 500, 280, 700, "left-top"), reg(320, 100, 560, 480, "right-bottom")]
    assert [r.text for r in X.order_regions(regs)] == ["left-top", "left-bottom", "right-top", "right-bottom"]


def test_runner_json_parsing_keeps_missing_pages_empty():
    data = {"pages": {"0": [{"role": "heading", "bbox": [72, 730, 540, 700], "level": 2, "text": "H"}]}}
    r = X._regions_from_json(data, 3)
    assert r[0][0].bbox.y0 == 700 and r[0][0].bbox.y1 == 730 and r[1] == [] and r[2] == []


@pytest.mark.parametrize("name,cls,key", [("openai", "OpenAIProvider", "OPENAI_API_KEY"),
                                          ("gemini", "GeminiProvider", "GEMINI_API_KEY")])
def test_gpt_and_gemini_providers_are_selectable(monkeypatch, name, cls, key):
    from pdfa11y.adapters.ai.gateway import build_provider
    monkeypatch.setenv("PDFA11Y_LLM_PROVIDER", name)
    monkeypatch.delenv("PDFA11Y_LLM_MODEL", raising=False)
    monkeypatch.delenv(key, raising=False)
    p = build_provider("llm")
    assert type(p).__name__ == cls and not p.local and p.supports_vision
    assert p.configured() == (False, "no model set (PDFA11Y_LLM_MODEL / PDFA11Y_VLM_MODEL)")
    monkeypatch.setenv("PDFA11Y_LLM_MODEL", "some-model")
    assert build_provider("llm").configured() == (False, f"{key} not set")
