"""D56: captioned figures take the route "figures" (baseline + VLM figure steps) when a VLM is available."""

from __future__ import annotations

import pytest

from pdfa11y.infrastructure.capabilities import Capability
from pdfa11y.pipeline import router
from pdfa11y.pipeline.config import RouterConfig, load_pipeline

ROUTES = {"baseline": "baseline", "hybrid": "hybrid", "preserve": "preserve", "figures": "figures"}
BASE = {"text_chars": 5000, "existing_tags_usable": False, "already_tagged": False, "uncaptioned_figures": 0,
        "formula_candidates": 0, "figure_captions": 0, "large_images": 0, "ocr_pages": 0, "scanned_pages": 0}


def _route(monkeypatch, vlm: bool, **features):
    monkeypatch.setattr(router, "document_features", lambda ir: {**BASE, **features})
    monkeypatch.setattr(router, "get_capability", lambda name: Capability(name, vlm, info={"local": False}))
    return router.select_route(None, RouterConfig(routes=ROUTES), allow_external_ai=True)  # type: ignore[arg-type]


@pytest.mark.parametrize("features", [{"figure_captions": 2}, {"large_images": 1}])
def test_captioned_figures_get_vlm_route(monkeypatch, features):
    d = _route(monkeypatch, True, **features)
    assert (d.route, d.rule) == ("figures", "R2c.captioned_figures")


def test_without_vlm_or_figures_stays_baseline(monkeypatch):
    assert _route(monkeypatch, False, figure_captions=2).rule == "R4.default_deterministic"
    assert _route(monkeypatch, True).rule == "R4.default_deterministic"


def test_scanned_pages_are_not_figures(monkeypatch):
    assert _route(monkeypatch, True, large_images=3, scanned_pages=3, ocr_pages=3).rule == "R3.scanned_after_ocr"


def test_uncaptioned_figures_keep_hybrid(monkeypatch):
    assert _route(monkeypatch, True, uncaptioned_figures=1, figure_captions=1).rule == "R2.genai_benefit"


def test_figures_pipeline_is_baseline_plus_figure_steps():
    base = [(s.stage, s.adapter) for s in load_pipeline("baseline").steps]
    fig = [(s.stage, s.adapter) for s in load_pipeline("figures").steps]
    assert [x for x in fig if x[1] not in ("genai_alt_text", "genai_long_description", "genai_title")] == base
    assert ("enrich", "genai_alt_text") in fig and ("enrich", "genai_long_description") in fig
    assert {s.adapter: s.params for s in load_pipeline("figures").steps} | {} == \
        {**{s.adapter: s.params for s in load_pipeline("baseline").steps},
         **{s.adapter: s.params for s in load_pipeline("figures").steps if s.adapter.startswith("genai")}}
