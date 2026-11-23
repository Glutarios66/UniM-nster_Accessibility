"""GenAI stage adapters.  All of them ground model output to existing IR
content (IDs, lines, graphics); model output can never introduce text that is
not in the PDF, and the writer remains the only component that edits the PDF.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Literal, Optional

from pydantic import BaseModel, Field

from pdfa11y.adapters.ai import prompts as P
from pdfa11y.adapters.ai.base import AIBudgetExceeded, AIError, AIImage, AIRequest, AIUnavailable
from pdfa11y.adapters.ai.gateway import AIGateway
from pdfa11y.adapters.ai.parallel import NotSent, call_all
from pdfa11y.adapters.ai.render import crop_png, render_page_png, visible_on_page
from pdfa11y.adapters.enrich.langdetect import alt_language_mismatch, detect, prompt_language
from pdfa11y.adapters.structure.rule_based import RuleBasedStructure, RuleStructureParams, _join, _marker
from pdfa11y.adapters.structure.tree_ops import (
    assign_reading_order, flatten_sections, normalize_heading_levels, regroup_sections, resequence_content,
)
from pdfa11y.ir.models import (
    ArtifactInfo, BBox, ContentRef, DocumentIR, Element, Evidence, GraphicKind, ListInfo, Provenance, Role, Severity,
)
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus


def _gateway(ctx) -> AIGateway:
    if ctx.ai is None:
        ctx.ai = AIGateway(allow_external=ctx.settings.allow_external_ai)
    return ctx.ai


def _usage(gw: AIGateway, start: int) -> dict:
    calls = gw.ledger[start:]
    return {"calls": len(calls), "ok": sum(c["status"] == "ok" for c in calls),
            "input_tokens": sum((c.get("usage") or {}).get("input_tokens", 0) for c in calls),
            "output_tokens": sum((c.get("usage") or {}).get("output_tokens", 0) for c in calls),
            "estimated_cost_usd": round(sum(c.get("cost_usd") or 0 for c in calls), 6),
            "models": sorted({f"{c['provider']}/{c['model']}" for c in calls})}


def _prov(adapter: StageAdapter, stage: str, req: AIRequest, resp=None, note: Optional[str] = None) -> Provenance:
    return Provenance(stage=stage, adapter=adapter.name, adapter_version=adapter.version,
                      method=f"genai:{req.purpose}", model=(f"{resp.provider}/{resp.model}" if resp else None),
                      prompt_hash=f"{req.prompt_version}:{req.prompt_hash()}", note=note)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s)).strip()


# ---------------------------------------------------------------------------
# Alt text (enrich)
# ---------------------------------------------------------------------------


class AltTextOut(BaseModel):
    decorative: bool
    alt_text: str = Field(max_length=1200)
    figure_type: str
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(max_length=2000)


class AltTextParams(AdapterParams):
    replace_caption_alt: bool = True  # replace caption-derived (baseline) alt text
    overwrite_existing: bool = False  # never overwrite author-provided alt unless explicitly enabled
    min_confidence: float = 0.5
    decorative_min_confidence: float = 0.85
    candidate_min_confidence: float = 0.7  # vector logo candidates: stricter, and any "decorative" keeps the artifact
    max_figures: int = 300  # cost guard; magazines easily have 50+ figures
    render_px: int = 1600
    check_language: bool = True  # D29: alt text clearly in another language -> one translation, else /Lang


class GenAIAltText(StageAdapter):
    name = "genai_alt_text"
    stage = Stage.ENRICH
    version = "1.0"
    description = "VLM-generated contextual alternative text / decorative classification for Figure elements."
    requires = ("vlm",)
    uses_genai = True
    deterministic = False
    Params = AltTextParams

    def run(self, ir: Optional[DocumentIR], ctx, params: AltTextParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        gw = _gateway(ctx)
        start = len(gw.ledger)
        figs = [e for e in ir.elements.values() if e.role == Role.FIGURE and e.pages and e.bbox is not None]
        todo = []
        for e in figs:
            src = e.attributes.get("alt_source")
            if e.alt and src not in ("caption",) and not params.overwrite_existing:
                continue
            if e.alt and src == "caption" and not params.replace_caption_alt:
                continue
            todo.append(e)
        todo = todo[: params.max_figures]
        renders: dict[int, bytes] = {}
        spans = ir.span_index()
        body_lang = text_language(ir) if params.check_language and todo else None  # D29: wrong catalog /Lang
        counts = {"figures": len(figs), "requested": len(todo), "alt_set": 0, "decorative": 0, "rejected": 0, "errors": 0}
        # E2: all requests are built first (document order, from the structure before this stage), only the calls run
        # in parallel, the results are applied below in the same order
        prepared: list[tuple[Element, AIRequest]] = []
        for e in todo:
            pg = e.pages[0]
            page = ir.pages[pg]
            nb = BBox(x0=e.bbox.x0 / page.width, y0=1 - e.bbox.y1 / page.height,
                      x1=e.bbox.x1 / page.width, y1=1 - e.bbox.y0 / page.height)
            if not visible_on_page(nb):  # drawn outside the page: nothing a VLM (or a reader) can see
                counts["offpage_skipped"] = counts.get("offpage_skipped", 0) + 1
                ir.add_issue("enrich.figure_outside_page", f"figure {e.id} lies outside the visible page; no alt text "
                             "requested", Severity.WARNING, stage="enrich", page=pg, element_id=e.id,
                             requirement_ids=["PER-02"])
                continue
            if pg not in renders:
                renders[pg] = render_page_png(ctx.working_pdf, pg, max_px=params.render_px)[0]
            crop = crop_png(renders[pg], nb)
            cap = ir.elements.get(e.caption_id).text if e.caption_id and e.caption_id in ir.elements else ""
            near = _context_text(ir, e, spans)
            label_text = " ".join(spans[r.ref_id].text for r in e.content if r.kind == "span")[:600]
            user = (f"Document title: {ir.metadata.title or '(unknown)'}\nDocument language: {ir.metadata.lang or 'unknown'} "
                    f"(write the alt text in this language)\n" +
                    P.fence(f"Caption: {cap or '(none)'}\nText labels inside the figure: {label_text or '(none)'}\n"
                            f"Surrounding text: {near}") +
                    "\nThe first image is the figure; the second is the full page for context.")
            req = AIRequest(purpose="alt_text", system=P.ALT_TEXT_SYSTEM, user_text=user, schema=P.ALT_TEXT_SCHEMA,
                            images=[AIImage(crop, label="Figure crop:"), AIImage(renders[pg], label="Full page:")],
                            max_tokens=2000, prompt_version=P.ALT_TEXT_VERSION)
            prepared.append((e, req))
        if prepared:
            gw.provider("vlm")  # resolve the provider once, before any thread uses it
        results = call_all(lambda r: gw.call("vlm", r, AltTextOut, stage="enrich"), [r for _, r in prepared],
                           stop_on=(AIUnavailable, AIBudgetExceeded))
        for i, ((e, req), res) in enumerate(zip(prepared, results)):
            if isinstance(res, AIUnavailable):
                raise res
            if isinstance(res, AIBudgetExceeded):
                counts["budget_stop"] = len(todo) - i
                ir.add_issue("enrich.genai_budget_reached", f"{res}; {counts['budget_stop']} figures not sent",
                             Severity.WARNING, stage="enrich", requirement_ids=["PER-02"])
                break
            if isinstance(res, NotSent):  # cannot precede a stop result; kept as a guard
                break
            if isinstance(res, AIError):
                counts["errors"] += 1
                ir.add_issue("enrich.genai_alt_failed", f"{e.id}: {res}", Severity.WARNING, stage="enrich",
                             element_id=e.id, requirement_ids=["PER-02"])
                continue
            if isinstance(res, BaseException):
                raise res
            out, resp = res
            alt = out.alt_text.strip()
            if is_vector_logo_candidate(e):
                if out.decorative or out.confidence < params.candidate_min_confidence or not alt or len(alt) > 1000:
                    revert_candidate(ir, e, f"VLM did not confirm (decorative={out.decorative}, "
                                            f"confidence={out.confidence})")
                    counts["candidates_rejected"] = counts.get("candidates_rejected", 0) + 1
                    continue
                counts["candidates_confirmed"] = counts.get("candidates_confirmed", 0) + 1
            if out.decorative and out.confidence >= params.decorative_min_confidence and not e.caption_id:
                e.role = Role.ARTIFACT
                e.artifact = ArtifactInfo(type="Layout", reason=f"VLM: decorative ({out.rationale[:120]})")
                e.decorative = True
                e.alt = None
                if e.existing_objgen is not None:  # preserve mode: existing Figure tag -> artifact (writer)
                    e.attributes["convert_to_artifact"] = True
                e.provenance.append(_prov(self, "enrich", req, resp, "decorative"))
                counts["decorative"] += 1
                _move_to_root(ir, e)
                continue
            if out.confidence < params.min_confidence or not alt or len(alt) > 1000:
                counts["rejected"] += 1
                e.evidence.append(Evidence(kind="genai_alt_rejected", value=out.confidence, detail=alt[:200]))
                ir.add_decision(stage="enrich", rule="genai.alt.reject", outcome="kept_previous",
                                reason=f"confidence {out.confidence} < {params.min_confidence} or invalid length",
                                features={"element": e.id})
                continue
            e.alt = alt
            e.attributes["alt_source"] = "genai"
            e.attributes["figure_type"] = out.figure_type
            e.confidence = out.confidence
            e.needs_review = out.confidence < 0.8
            e.provenance.append(_prov(self, "enrich", req, resp))
            e.evidence.append(Evidence(kind="genai_rationale", detail=out.rationale[:500]))
            counts["alt_set"] += 1
            if params.check_language:
                ensure_alt_language(ir, e, gw, self, "enrich", ir.metadata.lang, counts, body_lang)
        status = StageStatus.OK if counts["errors"] == 0 else StageStatus.PARTIAL
        return StageResult(ir=ir, status=status, counts=counts, usage=_usage(gw, start),
                           summary=", ".join(f"{k}={v}" for k, v in counts.items()))


def _context_text(ir: DocumentIR, fig: Element, spans) -> str:
    """Text of the elements immediately before/after the figure in reading order."""
    order = [e for e, _ in ir.walk() if e.role in (Role.P, Role.H1, Role.H2, Role.H3, Role.H4, Role.FIGURE, Role.CAPTION)]
    ids = [e.id for e in order]
    if fig.id not in ids:
        return ""
    i = ids.index(fig.id)
    before = " ".join(e.text for e in order[max(0, i - 2):i] if e.role != Role.FIGURE)[-700:]
    after = " ".join(e.text for e in order[i + 1:i + 3] if e.role != Role.FIGURE)[:500]
    return f"[before] {before} [after] {after}"


def is_vector_logo_candidate(el: Element) -> bool:
    return el.role == Role.FIGURE and any(ev.kind == "rule:vector-logo-candidate" for ev in el.evidence)


def revert_candidate(ir: DocumentIR, el: Element, reason: str) -> None:
    """An unconfirmed vector logo candidate becomes the artifact it was before (rule result kept)."""
    el.role = Role.ARTIFACT
    el.artifact = ArtifactInfo(type="Layout", reason=f"unclassified vector graphic; logo candidate not confirmed: {reason}")
    el.alt = None
    _move_to_root(ir, el)
    ir.add_decision(stage="enrich", rule="genai.logo_candidate.reject", outcome="kept_artifact", reason=reason[:200],
                    features={"element": el.id})


def _move_to_root(ir: DocumentIR, el: Element) -> None:
    if el.parent_id and el.parent_id != ir.root_id:
        ir.elements[el.parent_id].children.remove(el.id)
        el.parent_id = ir.root_id
        ir.elements[ir.root_id].children.append(el.id)
    el.reading_order = None


class AltLangOut(BaseModel):
    alt_text: str = Field(max_length=1200)


def text_language(ir: DocumentIR) -> Optional[str]:
    """Language of the page text (lingua, confidence >= 0.35), independent of the catalog /Lang."""
    text = " ".join(l.text for p in ir.pages for l in p.lines)[:20000]
    lang, conf, _, _ = detect(text)
    return lang if lang and conf >= 0.35 else None


def ensure_alt_language(ir: DocumentIR, el: Element, gw: AIGateway, adapter: StageAdapter, stage: str,
                        doc_lang: Optional[str], counts: dict, body_lang: Optional[str] = None) -> None:
    """A generated alt text that is clearly in another language than the document (D29).

    One text-only request translates it; the translation is kept only if lingua no longer sees another language
    and its length stays plausible.  Otherwise the alt text stays as it was and the Figure gets /Lang of the
    language it is written in, so that it is at least announced correctly.  If the alt text is in the language of
    the page text and only the document /Lang says otherwise (a wrong catalog /Lang), nothing is translated: the
    Figure only gets /Lang.  Never raises.
    """
    mm = alt_language_mismatch(el.alt, doc_lang)
    if mm is None:
        return
    found, conf = mm
    old = el.alt or ""
    counts["alt_lang_mismatch"] = counts.get("alt_lang_mismatch", 0) + 1
    feats = {"element": el.id, "detected": found, "confidence": conf, "document": doc_lang, "text": body_lang}
    if body_lang and body_lang == found:
        el.lang = found
        counts["alt_lang_tagged"] = counts.get("alt_lang_tagged", 0) + 1
        ir.add_decision(stage=stage, rule="genai.alt.language", outcome="kept_with_lang",
                        reason=f"alt text is in the language of the page text ('{found}'); document /Lang "
                               f"'{doc_lang}' differs, so it is not translated; Figure /Lang set", features=feats)
        return
    req = AIRequest(purpose="alt_text_language", system=P.ALT_LANG_SYSTEM, schema=P.ALT_LANG_SCHEMA, max_tokens=1000,
                    user_text=f"Requested language: {doc_lang}\n" + P.fence(f"Alternative text: {old}"),
                    prompt_version=P.ALT_LANG_VERSION)
    new, reason, resp = "", "", None
    try:
        out, resp = gw.call("vlm", req, AltLangOut, stage=stage)
        new = out.alt_text.strip()
    except AIError as exc:  # includes budget and unavailability: the alt text stays, the stage continues
        reason = f"translation failed: {type(exc).__name__}"
    if new and not reason:
        if len(new) > 1000 or len(new) > 2 * len(old) + 40:
            reason = "translation length implausible"
        elif alt_language_mismatch(new, doc_lang) is not None:
            reason = "translation still in another language"
    if new and not reason:
        el.alt = new
        el.attributes["alt_translated_from"] = found
        el.provenance.append(_prov(adapter, stage, req, resp, f"alt text translated from {found}"))
        counts["alt_lang_translated"] = counts.get("alt_lang_translated", 0) + 1
        ir.add_decision(stage=stage, rule="genai.alt.language", outcome="translated",
                        reason=f"alt text was in '{found}', document is '{doc_lang}'", features=feats)
        return
    el.lang = found
    counts["alt_lang_tagged"] = counts.get("alt_lang_tagged", 0) + 1
    ir.add_decision(stage=stage, rule="genai.alt.language", outcome="kept_with_lang", fallback=True,
                    reason=f"{reason or 'empty translation'}; Figure /Lang set to '{found}'", features=feats)
    ir.add_issue("enrich.alt_language_mismatch", f"{el.id}: alt text is in '{found}', document is '{doc_lang}' "
                 f"({reason or 'empty translation'}); /Lang set on the Figure", Severity.WARNING, stage=stage,
                 element_id=el.id, requirement_ids=["UND-01", "PER-02"])


# ---------------------------------------------------------------------------
# Hybrid structure refinement (structure)
# ---------------------------------------------------------------------------


class RefineBlock(BaseModel):
    id: str
    role: Literal["H1", "H2", "H3", "H4", "H5", "H6", "P", "Caption"]
    confidence: float = Field(ge=0, le=1)


class RefinePage(BaseModel):
    page: int
    order: list[str]
    confidence: float = Field(ge=0, le=1)


class RefineOut(BaseModel):
    blocks: list[RefineBlock]
    page_orders: list[RefinePage]
    notes: str = ""


class RefineParams(AdapterParams):
    # vector logo candidates are only created here: genai_alt_text (VLM) confirms them, otherwise they stay artifacts
    base: RuleStructureParams = Field(default_factory=lambda: RuleStructureParams(sections=False, vector_logo_candidates=True))
    min_role_confidence: float = 0.7
    min_order_confidence: float = 0.7
    max_blocks_per_call: int = 120
    # "full": every block and every page order is returned (refine-1.0); "changes": only corrections (refine-1.1,
    # shorter answers; D46 candidate). Missing blocks/pages keep the rule result in both cases.
    answer: Literal["full", "changes"] = "full"
    sections: bool = True
    refine_reading_order: bool = True


class LLMStructureRefiner(StageAdapter):
    name = "llm_refine"
    stage = Stage.STRUCTURE
    version = "1.0"
    description = "Rule-based structure refined by an LLM (heading roles/levels, per-page reading order), ID-grounded."
    requires = ("llm",)
    uses_genai = True
    deterministic = False
    Params = RefineParams

    def run(self, ir: Optional[DocumentIR], ctx, params: RefineParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        base = RuleBasedStructure()
        base_params = params.base.model_copy(update={"sections": False})
        res = base.run(ir, ctx, base_params)
        ir = res.ir
        assert ir is not None
        gw = _gateway(ctx)
        start = len(gw.ledger)
        root = ir.elements[ir.root_id]
        top = [ir.elements[c] for c in root.children if ir.elements[c].role != Role.ARTIFACT]
        candidates = [e for e in top if e.role in (Role.P, Role.CAPTION) or e.role.heading_level]
        spans = ir.span_index()
        counts = {"blocks_sent": 0, "role_changes": 0, "role_rejected_low_conf": 0, "unknown_ids": 0,
                  "pages_reordered": 0, "orders_rejected": 0}
        by_page: dict[int, list[Element]] = {}
        for e in top:
            if e.pages:
                by_page.setdefault(e.pages[0], []).append(e)
        prov_base = None
        # A request depends only on the rule-based roles and order of its own chunk, which earlier answers do not
        # change, so all chunks are prepared first, sent in parallel and applied in order (D45).
        prepared: list[tuple[int, list[Element], AIRequest]] = []
        for chunk_start in range(0, len(candidates), params.max_blocks_per_call):
            chunk = candidates[chunk_start: chunk_start + params.max_blocks_per_call]
            pages_in_chunk = sorted({e.pages[0] for e in chunk if e.pages})
            lines = []
            for e in chunk:
                sp = [spans[r.ref_id] for r in e.content if r.kind == "span" and r.ref_id in spans]
                size = round(sum(s.font_size for s in sp) / len(sp), 1) if sp else 0
                bold = round(sum(1 for s in sp if s.bold) / len(sp), 2) if sp else 0
                nb = sp[0].nbox if sp else None
                pos = f"x={nb.x0:.2f},y={nb.y0:.2f}" if nb else "?"
                lines.append(f"{e.id} | page {e.pages[0] if e.pages else '?'} | {pos} | size {size} | bold {bold} | "
                             f"{e.role.value} | {e.text[:140]}")
            order_hint = "\n".join(f"page {p}: " + " ".join(x.id for x in by_page.get(p, [])) for p in pages_in_chunk)
            changes = params.answer == "changes"
            order_rule = ("if you reorder a page, list ALL of its blocks in page_orders, "
                          if changes else "include ALL of them in page_orders, ")
            user = ("Blocks (id | page | position | font size | bold ratio | current role | text):\n" +
                    P.fence("\n".join(lines)) +
                    f"\nAll top-level blocks per page in the current order ({order_rule}"
                    f"including figure/list/table groups):\n{order_hint}\nBody font size is {base_params.heading_size_ratio and _body(ir)}.")
            req = AIRequest(purpose="structure_refine", system=P.REFINE_CHANGES_SYSTEM if changes else P.REFINE_SYSTEM,
                            user_text=user, schema=P.REFINE_SCHEMA, max_tokens=8000,
                            prompt_version=P.REFINE_CHANGES_VERSION if changes else P.REFINE_VERSION)
            prepared.append((chunk_start, chunk, req))
        if prepared:
            gw.provider("llm")  # resolve the provider once, before any thread uses it
        results = call_all(lambda r: gw.call("llm", r, RefineOut, stage="structure"), [r for _, _, r in prepared],
                           stop_on=(AIUnavailable,))
        for (chunk_start, chunk, req), res in zip(prepared, results):
            if isinstance(res, AIUnavailable):
                raise res
            if isinstance(res, NotSent):  # cannot precede a stop result; kept as a guard
                break
            if isinstance(res, BaseException) and not isinstance(res, AIError):
                raise res
            exc = res if isinstance(res, AIError) else None
            if exc is not None:
                # transparent per-chunk fallback: the rule-based roles/order of this chunk are kept
                counts["chunks_failed"] = counts.get("chunks_failed", 0) + 1
                ir.add_issue("structure.genai_refine_failed", f"blocks {chunk[0].id}..{chunk[-1].id}: {exc}"[:400],
                             Severity.WARNING, stage="structure")
                ir.add_decision(stage="structure", rule="llm.refine.chunk_failed", outcome="kept_rule_structure",
                                reason=f"{type(exc).__name__}: {str(exc)[:200]}",
                                features={"chunk_start": chunk_start, "blocks": len(chunk)})
                continue
            out, resp = res
            prov_base = _prov(self, "structure", req, resp)
            counts["blocks_sent"] += len(chunk)
            known = {e.id: e for e in chunk}
            for b in out.blocks:
                el = known.get(b.id)
                if el is None:
                    counts["unknown_ids"] += 1
                    continue
                new_role = Role(b.role)
                if new_role == el.role:
                    continue
                if b.confidence < params.min_role_confidence:
                    counts["role_rejected_low_conf"] += 1
                    el.evidence.append(Evidence(kind="llm_role_rejected", value={"proposed": b.role, "conf": b.confidence}))
                    continue
                if new_role.heading_level and el.role.heading_level is None:
                    # D77: the guards of the rule-based analysis also hold for the model's proposals (lehrreich p. 48:
                    # the info-box figures and the “i” icon became H2-H5)
                    from pdfa11y.adapters.structure.rule_based import heading_veto
                    why = heading_veto(el.text or "", {ev.kind for ev in el.evidence})
                    if why:
                        counts["role_rejected_guard"] = counts.get("role_rejected_guard", 0) + 1
                        el.evidence.append(Evidence(kind="llm_role_rejected",
                                                    value={"proposed": b.role, "conf": b.confidence, "guard": why}))
                        continue
                el.evidence.append(Evidence(kind="llm_role_change", value={"from": el.role.value, "to": b.role,
                                                                           "conf": b.confidence}))
                el.role = new_role
                el.heading_level = new_role.heading_level
                el.confidence = b.confidence
                el.provenance.append(prov_base)
                counts["role_changes"] += 1
            if params.refine_reading_order:
                for po in out.page_orders:
                    page_els = by_page.get(po.page)
                    if not page_els:
                        continue
                    ids = [e.id for e in page_els]
                    if sorted(po.order) != sorted(ids):
                        counts["orders_rejected"] += 1
                        ir.add_decision(stage="structure", rule="llm.order.reject", outcome="kept_rule_order",
                                        reason="proposed order is not a permutation of the page's blocks",
                                        features={"page": po.page, "missing": sorted(set(ids) - set(po.order))[:5],
                                                  "unknown": sorted(set(po.order) - set(ids))[:5]})
                        continue
                    if po.order == ids:
                        continue
                    if po.confidence < params.min_order_confidence:
                        counts["orders_rejected"] += 1
                        continue
                    positions = [root.children.index(i) for i in ids]
                    for pos, new_id in zip(sorted(positions), po.order):
                        root.children[pos] = new_id
                    counts["pages_reordered"] += 1
                    ir.add_decision(stage="structure", rule="llm.order.accept", outcome="reordered",
                                    reason=f"LLM reading order accepted (conf {po.confidence})", features={"page": po.page})
        prov = prov_base or Provenance(stage="structure", adapter=self.name, method="tree-normalisation")
        counts["levels_normalised"] = normalize_heading_levels(ir, prov)
        if params.sections:
            regroup_sections(ir, prov)
        resequence_content(ir)
        assign_reading_order(ir)
        return StageResult(ir=ir, status=StageStatus.OK, counts=counts, usage=_usage(gw, start),
                           summary=", ".join(f"{k}={v}" for k, v in counts.items()))


def _body(ir: DocumentIR) -> float:
    from collections import Counter
    c: Counter = Counter()
    for p in ir.pages:
        for s in p.spans:
            c[round(s.font_size * 2) / 2] += len(s.text)
    return c.most_common(1)[0][0] if c else 10.0


# ---------------------------------------------------------------------------
# Image-first page structure (structure)
# ---------------------------------------------------------------------------


class PageRegion(BaseModel):
    role: Literal["title", "heading", "paragraph", "list_item", "caption", "figure", "table", "header", "footer",
                  "page_number", "footnote", "other"]
    level: int = 0
    bbox: list[float]
    text_start: str = ""
    alt_text: str = ""
    confidence: float = Field(ge=0, le=1, default=0.5)


class PageOut(BaseModel):
    regions: list[PageRegion]


class VLMPageParams(AdapterParams):
    render_px: int = 1400
    min_text_similarity: float = 0.55
    bbox_pad: float = 0.01
    use_rule_tables: bool = True  # cell structure for VLM-detected tables via the deterministic table extractor
    max_pages: int = 100
    language_in_prompt: bool = True  # D29: document language in the user text (prompt page-1.2)
    check_language: bool = True  # D29: alt text clearly in another language -> one translation, else /Lang


class VLMPageStructure(StageAdapter):
    name = "vlm_page_structure"
    stage = Stage.STRUCTURE
    version = "1.0"
    description = "Image-first: a VLM segments rendered pages; regions are aligned back to PDF lines (geometry + text)."
    requires = ("vlm",)
    uses_genai = True
    deterministic = False
    Params = VLMPageParams

    def run(self, ir: Optional[DocumentIR], ctx, params: VLMPageParams) -> StageResult:  # type: ignore[override]
        from pdfa11y.adapters.structure.regions import Region, RegionParams, build_from_regions
        assert ir is not None
        gw = _gateway(ctx)
        start = len(gw.ledger)
        regions: dict[int, Optional[list[Region]]] = {}
        prov_last = None
        failed: list[str] = []
        try:
            units = getattr(gw.provider("vlm"), "bbox_units", "norm1000")
        except AIError:
            units = "norm1000"  # the call below raises the same error and the page falls back to the rules
        pixel_guard = 0
        lang, lang_source = prompt_language(ir) if params.language_in_prompt else (None, "off")
        lang_line = f" Document language: {lang}. Write every alt_text in this language." if lang else ""
        if params.language_in_prompt:
            ir.add_decision(stage="structure", rule="vlm.prompt_language", outcome=lang or "none",
                            reason=f"document language for the alt texts ({lang_source})", features={"source": lang_source})
        for page in ir.pages[: params.max_pages]:
            png, W, H = render_page_png(ctx.working_pdf, page.index, max_px=params.render_px)
            req = AIRequest(purpose="page_structure", system=P.page_system(units, W, H), schema=P.PAGE_SCHEMA,
                            user_text=f"Page {page.index + 1} of {len(ir.pages)}. Return all regions in reading order."
                                      + lang_line,
                            images=[AIImage(png)], max_tokens=8000, prompt_version=P.PAGE_VERSION)
            try:
                out, resp = gw.call("vlm", req, PageOut, stage="structure")
            except AIError as exc:
                # one unusable page (e.g. truncated answer) falls back to the rules; the document continues
                regions[page.index] = None
                failed.append(f"p{page.index + 1}: {type(exc).__name__}: {str(exc)[:80]}")
                if isinstance(exc, AIBudgetExceeded):
                    for rest in ir.pages[page.index + 1: params.max_pages]:
                        regions[rest.index] = None
                    break
                continue
            prov_last = _prov(self, "structure", req, resp)
            regs = []
            boxes = [r.bbox for r in out.regions if len(r.bbox) == 4]
            # a model asked for 0-1000 that answers in pixels shows values clearly above 1000 (render_px > 1000)
            page_px = units == "pixels" or (bool(boxes) and max(max(b) for b in boxes) > 1050)
            if page_px and units != "pixels":
                pixel_guard += 1
            for r in out.regions:
                if len(r.bbox) != 4:
                    continue
                if page_px:  # pixels of the image, origin top-left
                    x0, y0, x1, y1 = r.bbox[0] / W, r.bbox[1] / H, r.bbox[2] / W, r.bbox[3] / H
                else:  # 0-1000 normalised, origin top-left
                    x0, y0, x1, y1 = [v / 1000 for v in r.bbox]
                regs.append(Region(role=r.role, level=r.level, text=r.text_start, confidence=r.confidence, alt=r.alt_text,
                                   bbox=BBox(x0=min(x0, x1) * page.width, x1=max(x0, x1) * page.width,
                                             y0=(1 - max(y0, y1)) * page.height, y1=(1 - min(y0, y1)) * page.height)))
            regions[page.index] = regs
        for page in ir.pages[params.max_pages:]:
            regions[page.index] = None
        prov = prov_last or Provenance(stage="structure", adapter=self.name, method="fallback:rules")
        pad = params.bbox_pad * max((p.width for p in ir.pages), default=600)
        stats = build_from_regions(ir, ctx, regions, RegionParams(adapter=self.name, decision_prefix="vlm", min_text_similarity=params.min_text_similarity,
                                                                   pad=pad, use_rule_tables=params.use_rule_tables), prov)
        if params.check_language and lang:
            body_lang = text_language(ir)
            for el in [e for e in ir.elements.values() if e.role == Role.FIGURE and e.alt
                       and e.attributes.get("alt_source") == self.name]:
                ensure_alt_language(ir, el, gw, self, "structure", lang, stats, body_lang)
        if pixel_guard:
            stats["pages_pixel_boxes_detected"] = pixel_guard
            ir.add_decision(stage="structure", rule="vlm.bbox.pixels_detected", outcome=f"{pixel_guard} pages",
                            reason="0-1000 boxes were requested but values above 1000 came back; read as image pixels",
                            features={"provider_units": units})
        if failed:
            ir.add_issue("structure.vlm_pages_failed", f"{len(failed)} pages without VLM result (rule-based instead): "
                         + "; ".join(failed[:5]), Severity.WARNING, stage="structure")
        status = StageStatus.OK if stats["rejected_unaligned"] == 0 and not failed else StageStatus.PARTIAL
        return StageResult(ir=ir, status=status, counts=stats, usage=_usage(gw, start), outputs={"bbox_units": units},
                           summary=", ".join(f"{k}={v}" for k, v in stats.items()) + f", bbox_units={units}")


def _graphic_owned(ir: DocumentIR, gid: str) -> bool:
    return any(r.ref_id == gid for e in ir.elements.values() for r in e.content)


def _rule_tables(ir: DocumentIR, ctx):
    """Run the deterministic table extractor once; return a lookup(page, span_ids) -> table subtree."""
    import copy
    tmp = copy.deepcopy(ir)
    RuleBasedStructure().run(tmp, ctx, RuleStructureParams(sections=False))
    tables = [e for e in tmp.elements.values() if e.role == Role.TABLE]

    def lookup(page: int, sids: list[str]):
        sset = set(sids)
        for t in tables:
            refs = [r for d in _subtree(tmp, t.id) for r in tmp.elements[d].content]
            first_page = t.pages[0] if t.pages else min((r.page for r in refs), default=None)  # Table has no own content
            if first_page != page:
                continue
            tspans = {r.ref_id for r in refs}
            if tspans and len(tspans & sset) >= 0.5 * len(tspans):
                return tmp, t.id
        return None
    return lookup


def _subtree(ir: DocumentIR, eid: str) -> list[str]:
    out, stack = [], [eid]
    while stack:
        x = stack.pop()
        out.append(x)
        stack.extend(ir.elements[x].children)
    return out


def _graft_table(ir: DocumentIR, t, root: Element) -> None:
    src, tid = t
    ids = _subtree(src, tid)
    for x in ids:
        el = src.elements[x].model_copy(deep=True)
        new_id = "vt-" + x
        el.id = new_id
        el.children = ["vt-" + c for c in el.children]
        el.parent_id = root.id if x == tid else "vt-" + el.parent_id
        if el.caption_id:
            el.caption_id = "vt-" + el.caption_id
        if el.caption_for:
            el.caption_for = "vt-" + el.caption_for
        if el.table_cell:
            el.table_cell.header_ids = ["vt-" + h for h in el.table_cell.header_ids]
        ir.elements[new_id] = el
    root.children.append("vt-" + tid)
