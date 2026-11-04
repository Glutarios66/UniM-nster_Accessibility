"""Automatic, content-driven pipeline selection with transparent rules.

The router runs after the auto pipeline's prelude (parse, optional OCR,
layout) and inspects the IR profile plus available capabilities.  Rules are
evaluated in order; the first matching rule wins.  Every evaluation is logged as
a Decision with the features it used, including fallbacks when the preferred
route is unavailable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pdfa11y.infrastructure.capabilities import get_capability
from pdfa11y.ir.models import DocumentIR, GraphicKind, Role
from pdfa11y.pipeline.config import RouterConfig


@dataclass
class RouteDecision:
    route: str
    pipeline: str
    rule: str
    reason: str
    features: dict[str, Any] = field(default_factory=dict)
    fallback_from: str | None = None


def document_features(ir: DocumentIR) -> dict[str, Any]:
    pages = ir.pages
    n = max(len(pages), 1)
    tables = 0
    figures = 0
    for p in pages:
        rules = sum(1 for g in p.graphics if g.is_line or g.is_rect)
        if rules >= 6:
            tables += 1
        area = p.width * p.height
        figures += sum(1 for g in p.graphics if g.kind in (GraphicKind.IMAGE, GraphicKind.INLINE_IMAGE)
                       and 0.01 * area < g.bbox.area and not (p.features.is_scanned and g.bbox.area > 0.5 * area))
    text = " ".join(l.text for p in pages for l in p.lines)
    import re
    captions = len(re.findall(r"(?:^|\s)(?:figure|fig\.|abbildung|abb\.)\s*\d+", text, re.I))
    f = {
        "pages": len(pages),
        "category": ir.profile.category,
        "scanned_pages": ir.profile.scanned_pages,
        "ocr_pages": sum(1 for p in pages if p.features.invisible_text_chars > 0),
        "already_tagged": ir.profile.already_tagged,
        "existing_tags_usable": bool(ir.tagging.usable),
        "existing_tag_problems": ir.tagging.problems[:5],
        "multi_column_pages": sum(1 for p in pages if p.features.column_count > 1),
        "table_candidate_pages": tables,
        "large_images": figures,
        "figure_captions": captions,
        "uncaptioned_figures": max(0, figures - captions),
        "unmapped_unicode_ratio": round(sum(p.features.unmapped_unicode_chars for p in pages) /
                                        max(1, sum(p.features.char_count for p in pages)), 4),
        "text_chars": sum(p.features.char_count + p.features.invisible_text_chars for p in pages),
    }
    f["complexity"] = ("complex" if (f["multi_column_pages"] >= max(1, n // 2) or tables >= 1 or f["uncaptioned_figures"] >= 1)
                       else "moderate" if (f["multi_column_pages"] or figures) else "simple")
    ir.profile.complexity = f["complexity"]
    ir.profile.table_candidate_count = tables
    ir.profile.figure_candidate_count = figures
    return f


def select_route(ir: DocumentIR, cfg: RouterConfig, allow_external_ai: bool) -> RouteDecision:
    f = document_features(ir)
    routes = cfg.routes
    llm = get_capability("llm")
    vlm = get_capability("vlm")
    genai_ok = llm.available and (allow_external_ai or llm.info.get("local", False))
    vlm_ok = vlm.available and (allow_external_ai or vlm.info.get("local", False))
    f["llm_available"] = genai_ok
    f["vlm_available"] = vlm_ok

    if f["text_chars"] == 0:
        return RouteDecision("baseline", routes["baseline"], "R0.no_text",
                             "no text layer even after text recovery; deterministic path tags graphics only", f)
    if f["existing_tags_usable"] and "preserve" in routes:
        return RouteDecision("preserve", routes["preserve"], "R1.usable_existing_tags",
                             "existing structure tree is complete and consistent; improve it instead of replacing", f)
    if f["already_tagged"]:
        f["tags_rejected_because"] = f["existing_tag_problems"]
    complex_doc = (f["multi_column_pages"] >= cfg.multi_column_pages_min or f["table_candidate_pages"] >= cfg.tables_min
                   or f["uncaptioned_figures"] >= cfg.uncaptioned_figures_min)
    if complex_doc and cfg.prefer_genai_for_complex and "hybrid" in routes:
        if genai_ok:
            return RouteDecision("hybrid", routes["hybrid"], "R2.complex_with_genai",
                                 "complex layout (columns/tables/uncaptioned figures) and a GenAI provider is enabled", f)
        reason = ("complex layout would benefit from GenAI refinement, but no LLM provider is available"
                  if not llm.available else "LLM configured but external transmission is not allowed (PDFA11Y_ALLOW_EXTERNAL_AI)")
        return RouteDecision("baseline", routes["baseline"], "R2b.complex_without_genai", reason, f, fallback_from="hybrid")
    if f["ocr_pages"] or f["scanned_pages"]:
        return RouteDecision("baseline", routes["baseline"], "R3.scanned_after_ocr",
                             "scanned pages received an OCR text layer; deterministic structure inference", f)
    return RouteDecision("baseline", routes["baseline"], "R4.default_deterministic",
                         "born-digital document without complexity triggers", f)


_ = Role
