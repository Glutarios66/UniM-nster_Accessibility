"""Automatic, content-driven pipeline selection with transparent rules.

The router runs after the auto pipeline's prelude (parse, optional OCR,
layout) and inspects the IR profile plus available capabilities.  Rules are
evaluated in order; the first matching rule wins.  Every evaluation is logged as
a Decision with the features it used, including fallbacks when the preferred
route is unavailable.

The rules follow the benchmark in docs/technology-benchmark.md: usable tags are kept,
and GenAI is chosen where it measurably helps (figures without a caption, formulas),
not because a layout is complex.
"""

from __future__ import annotations

import re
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


MATH_FONT_RE = re.compile(r"(?:^|\+)(?:CMMI|CMSY|CMEX|MSBM|MSAM|STIXMath|STIX\w*Math|CambriaMath|LatinModernMath|XITSMath|"
                          r"MathJax|AsanaMath)", re.I)


def math_font_chars(ir: DocumentIR) -> int:
    """Characters set in a math font; Symbol is left out, documents use it for bullets."""
    return sum(len(s.text) for p in ir.pages for s in p.spans if MATH_FONT_RE.search(s.font_name or ""))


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
        "formula_candidates": math_font_chars(ir),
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
    # why a configured provider is not used (unreachable, key, consent): recorded so that a run on the path without
    # GenAI shows the cause instead of looking like a document without GenAI benefit
    unavailable = "; ".join(f"{c.name}: {c.detail}" for c, ok in ((llm, genai_ok), (vlm, vlm_ok))
                            if not ok and c.info.get("provider") not in (None, "none"))
    if unavailable:
        f["genai_unavailable"] = unavailable[:300]

    if f["text_chars"] == 0:
        return RouteDecision("baseline", routes["baseline"], "R0.no_text",
                             "no text layer even after text recovery; deterministic path tags graphics only", f)
    if f["existing_tags_usable"] and "preserve" in routes:
        return RouteDecision("preserve", routes["preserve"], "R1.usable_existing_tags",
                             "existing structure tree is complete and consistent; improve it instead of replacing", f)
    if f["already_tagged"]:
        f["tags_rejected_because"] = f["existing_tag_problems"]
    genai_benefit = (f["uncaptioned_figures"] >= cfg.uncaptioned_figures_min or f["formula_candidates"] >= cfg.formula_chars_min)
    if genai_benefit and cfg.prefer_genai and "hybrid" in routes:
        if genai_ok and vlm_ok:
            return RouteDecision("hybrid", routes["hybrid"], "R2.genai_benefit",
                                 "figures without a caption or formulas, where GenAI measurably helps, and a provider is enabled", f)
        reason = ("figures or formulas would benefit from GenAI, but no provider is available"
                  if not (llm.available and vlm.available) else
                  "GenAI configured but external transmission is not allowed (PDFA11Y_ALLOW_EXTERNAL_AI)")
        return RouteDecision("baseline", routes["baseline"], "R2b.genai_benefit_without_genai", reason, f, fallback_from="hybrid")
    figures = f["figure_captions"] >= 1 or f["large_images"] >= 1
    scanned = bool(f["ocr_pages"] or f["scanned_pages"])  # a page scan counts as a large image, not as a figure
    if figures and not scanned and cfg.captioned_figures_genai and "figures" in routes and vlm_ok:
        # D56: a caption names a figure but does not describe it; without a VLM the caption stays the provisional
        # alt text (needs_review) and the document takes R4
        return RouteDecision("figures", routes["figures"], "R2c.captioned_figures",
                             "figures have captions; the VLM writes their alternative text (structure stays rule-based)", f)
    # D66: with an LLM the deterministic path also gets the GenAI title step (it acts only when no usable title
    # exists: file name, generic label, broken text); the structure stays rule-based either way
    titled = genai_ok and cfg.title_genai and "baseline_title" in routes
    route = "baseline_title" if titled else "baseline"
    title_note = "; GenAI title only if no usable title exists" if titled else ""
    if not titled and f.get("genai_unavailable"):
        title_note = f"; GenAI not available ({f['genai_unavailable']})"
    if f["ocr_pages"] or f["scanned_pages"]:
        return RouteDecision(route, routes[route], "R3.scanned_after_ocr",
                             "scanned pages received an OCR text layer; deterministic structure inference" + title_note, f)
    return RouteDecision(route, routes[route], "R4.default_deterministic",
                         "born-digital document without figures (or no VLM for them); deterministic path" + title_note, f)


_ = Role
