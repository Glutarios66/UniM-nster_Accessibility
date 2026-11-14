"""Execution report: what was selected for this document, with which technologies, and why.

Built from the run manifest, so it states what actually happened rather than what a pipeline file intended.
Written as ``execution_report.json`` next to the other artifacts and printed by the CLI.
"""

from __future__ import annotations

from typing import Any

SCHEMA_VERSION = "1.0"
STAGE_LABEL = {"parse": "PDF parsing", "text_recovery": "Text recovery (OCR)", "layout": "Layout & feature extraction",
               "structure": "Document structure analysis", "enrich": "Semantic tagging & enrichment",
               "write": "Structure tree construction", "validate": "Validation"}
FEATURES = ("pages", "category", "complexity", "scanned_pages", "ocr_pages", "already_tagged", "existing_tags_usable",
            "tags_rejected_because", "multi_column_pages", "table_candidate_pages", "large_images", "figure_captions",
            "uncaptioned_figures", "formula_candidates", "text_chars", "llm_available", "vlm_available")


def _is_fallback(d: dict[str, Any]) -> bool:
    return bool(d.get("fallback")) or d.get("rule") == "capability"


def build_execution_report(manifest: dict[str, Any]) -> dict[str, Any]:
    route = manifest.get("route")
    stages = manifest.get("stages") or []
    decisions = manifest.get("decisions") or []
    ai = (manifest.get("ai") or {}).get("totals") or {}
    roles = (manifest.get("ai") or {}).get("roles") or {}
    metrics = manifest.get("metrics") or {}
    technologies = [{"stage": s["stage"], "label": STAGE_LABEL.get(s["stage"], s["stage"]), "technology": s["adapter"],
                     "status": s["status"], "duration_s": s.get("duration_s"), "params": s.get("params") or {},
                     "fallback_from": s.get("fallback_from"), "note": (s.get("error") or s.get("summary") or "")[:240]}
                    for s in stages]
    fallbacks = [{"stage": d["stage"], "rule": d["rule"], "outcome": d["outcome"], "reason": d["reason"]}
                 for d in decisions if _is_fallback(d)]
    fallbacks += [{"stage": s["stage"], "rule": "stage.fallback", "outcome": s["adapter"],
                   "reason": f"{s['fallback_from']} could not be used"} for s in stages if s.get("fallback_from")]
    fallbacks += [{"stage": s["stage"], "rule": "stage.optional_failed", "outcome": "skipped",
                   "reason": (s.get("error") or s.get("summary") or "")[:240]}
                  for s in stages if s["status"] in ("failed", "unavailable")]
    calls = ai.get("calls") or 0
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": manifest.get("run_id"),
        "document": (manifest.get("source") or {}).get("filename"),
        "status": manifest.get("status"),
        "requested_pipeline": manifest.get("pipeline"),
        "selected_pipeline": (route or {}).get("pipeline") or manifest.get("pipeline"),
        "selection": ({"mode": "automatic", "rule": route.get("rule"), "reason": route.get("reason"),
                       "fallback_from": route.get("fallback_from")} if route else
                      {"mode": "explicit", "rule": None, "reason": "pipeline chosen by the caller", "fallback_from": None}),
        "document_characteristics": {k: (route.get("features") or {}).get(k) for k in FEATURES
                                     if k in (route.get("features") or {})} if route else {},
        "technologies": technologies,
        "decisions": [{"stage": d["stage"], "rule": d["rule"], "outcome": d["outcome"], "reason": d["reason"]}
                      for d in decisions if d["stage"] in ("route", "structure", "write") or _is_fallback(d)][:200],
        "fallbacks": fallbacks,
        "genai": {"used": calls > 0, "calls": calls, "external_transmission_allowed": (manifest.get("ai") or {}).get(
            "external_transmission_allowed"), "credits": max(ai.get("unigpt_credits") or 0, ai.get("unigpt_reported_cost") or 0),
            "models": sorted({r["model"] for k, r in roles.items() if calls and r.get("model")})},
        "outcome": {"verapdf_profile": metrics.get("verapdf_profile"), "verapdf_compliant": metrics.get("verapdf_compliant"),
                    "verapdf_failed_rules": metrics.get("verapdf_failed_rules"),
                    "pdfua_identifier_set": metrics.get("conformance_claimed"), "needs_review_elements": metrics.get("needs_review_elements")},
        "independent_evaluation": metrics.get("pdfeval") or {"ran": False},
    }


def render_text(rep: dict[str, Any]) -> list[str]:
    sel = rep["selection"]
    out = [f"  selected pipeline: {rep['selected_pipeline']} ({sel['mode']})"]
    if sel["mode"] == "automatic":
        out.append(f"    reason: {sel['rule']} - {sel['reason']}")
        if sel.get("fallback_from"):
            out.append(f"    fallback from: {sel['fallback_from']}")
    c = rep["document_characteristics"]
    if c:
        out.append("  document: " + ", ".join(f"{k}={c[k]}" for k in c if c[k] not in (None, [], "")))
    out.append("  technologies:")
    seen = set()
    for t in rep["technologies"]:
        if t["status"] == "skipped":
            continue
        key = (t["stage"], t["technology"])
        if key not in seen:
            seen.add(key)
            out.append(f"    {t['label']:<31} {t['technology']}")
    if rep["fallbacks"]:
        out.append("  fallbacks:")
        out += [f"    {f['stage']}: {f['rule']} -> {f['outcome']} ({f['reason'][:100]})" for f in rep["fallbacks"]]
    g = rep["genai"]
    out.append(f"  GenAI: {'used, ' + str(g['calls']) + ' calls, ' + ', '.join(g['models']) + f', {g['credits']:.4f} credits' if g['used'] else 'not used'}"
               f" (external transmission allowed: {g['external_transmission_allowed']})")
    return out
