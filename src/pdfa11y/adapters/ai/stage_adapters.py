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
from pdfa11y.adapters.ai.render import crop_png, render_page_png
from pdfa11y.adapters.structure.rule_based import RuleBasedStructure, RuleStructureParams, _join, _marker
from pdfa11y.adapters.structure.tree_ops import (
    assign_reading_order, flatten_sections, normalize_heading_levels, regroup_sections, resequence_content,
)
from pdfa11y.adapters.validation.checks import CheckResult, CheckStatus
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
    max_figures: int = 300  # cost guard; magazines easily have 50+ figures
    render_px: int = 1600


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
        counts = {"figures": len(figs), "requested": len(todo), "alt_set": 0, "decorative": 0, "rejected": 0, "errors": 0}
        for e in todo:
            pg = e.pages[0]
            page = ir.pages[pg]
            if pg not in renders:
                renders[pg] = render_page_png(ctx.working_pdf, pg, max_px=params.render_px)[0]
            nb = BBox(x0=e.bbox.x0 / page.width, y0=1 - e.bbox.y1 / page.height,
                      x1=e.bbox.x1 / page.width, y1=1 - e.bbox.y0 / page.height)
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
            try:
                out, resp = gw.call("vlm", req, AltTextOut, stage="enrich")
            except AIUnavailable:
                raise
            except AIBudgetExceeded as exc:
                counts["budget_stop"] = len(todo) - todo.index(e)
                ir.add_issue("enrich.genai_budget_reached", f"{exc}; {counts['budget_stop']} figures not sent",
                             Severity.WARNING, stage="enrich", requirement_ids=["PER-02"])
                break
            except AIError as exc:
                counts["errors"] += 1
                ir.add_issue("enrich.genai_alt_failed", f"{e.id}: {exc}", Severity.WARNING, stage="enrich",
                             element_id=e.id, requirement_ids=["PER-02"])
                continue
            alt = out.alt_text.strip()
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


def _move_to_root(ir: DocumentIR, el: Element) -> None:
    if el.parent_id and el.parent_id != ir.root_id:
        ir.elements[el.parent_id].children.remove(el.id)
        el.parent_id = ir.root_id
        ir.elements[ir.root_id].children.append(el.id)
    el.reading_order = None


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
    base: RuleStructureParams = Field(default_factory=lambda: RuleStructureParams(sections=False))
    min_role_confidence: float = 0.7
    min_order_confidence: float = 0.7
    max_blocks_per_call: int = 120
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
            user = ("Blocks (id | page | position | font size | bold ratio | current role | text):\n" +
                    P.fence("\n".join(lines)) +
                    f"\nAll top-level blocks per page in the current order (include ALL of them in page_orders, "
                    f"including figure/list/table groups):\n{order_hint}\nBody font size is {base_params.heading_size_ratio and _body(ir)}.")
            req = AIRequest(purpose="structure_refine", system=P.REFINE_SYSTEM, user_text=user, schema=P.REFINE_SCHEMA,
                            max_tokens=8000, prompt_version=P.REFINE_VERSION)
            try:
                out, resp = gw.call("llm", req, RefineOut, stage="structure")
            except AIUnavailable:
                raise
            except AIError as exc:
                # transparent per-chunk fallback: the rule-based roles/order of this chunk are kept
                counts["chunks_failed"] = counts.get("chunks_failed", 0) + 1
                ir.add_issue("structure.genai_refine_failed", f"blocks {chunk[0].id}..{chunk[-1].id}: {exc}"[:400],
                             Severity.WARNING, stage="structure")
                ir.add_decision(stage="structure", rule="llm.refine.chunk_failed", outcome="kept_rule_structure",
                                reason=f"{type(exc).__name__}: {str(exc)[:200]}",
                                features={"chunk_start": chunk_start, "blocks": len(chunk)})
                continue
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
        assert ir is not None
        gw = _gateway(ctx)
        start = len(gw.ledger)
        spans = ir.span_index()
        ir.elements = {}
        root = Element(id="v-root", role=Role.DOCUMENT, source_adapter=self.name)
        ir.elements[root.id] = root
        ir.root_id = root.id
        n = [0]
        seq = [0]
        stats = {"regions": 0, "aligned": 0, "rejected_unaligned": 0, "lines_unclaimed": 0, "figures": 0,
                 "artifacts": 0, "tables_from_rules": 0}
        prov_last = None

        def new(role: Role, parent: Element, **kw) -> Element:
            n[0] += 1
            el = Element(id=f"v{n[0]}", role=role, parent_id=parent.id, source_adapter=self.name, **kw)
            ir.elements[el.id] = el
            parent.children.append(el.id)
            return el

        def attach(el: Element, span_ids: list[str]) -> None:
            for sid in span_ids:
                s = spans[sid]
                el.content.append(ContentRef(kind="span", ref_id=sid, page=s.page, seq=seq[0]))
                seq[0] += 1
                if s.page not in el.pages:
                    el.pages.append(s.page)
            sp = [spans[r.ref_id] for r in el.content if r.kind == "span"]
            el.text = _join(sp)
            el.bbox = BBox.union_all([s.bbox for s in sp])

        table_lookup = None
        if params.use_rule_tables:
            table_lookup = _rule_tables(ir, ctx)
        for page in ir.pages[: params.max_pages]:
            png, W, H = render_page_png(ctx.working_pdf, page.index, max_px=params.render_px)
            req = AIRequest(purpose="page_structure", system=P.PAGE_SYSTEM, schema=P.PAGE_SCHEMA,
                            user_text=f"Page {page.index + 1} of {len(ir.pages)}. Return all regions in reading order.",
                            images=[AIImage(png)], max_tokens=8000, prompt_version=P.PAGE_VERSION)
            out, resp = gw.call("vlm", req, PageOut, stage="structure")
            prov_last = _prov(self, "structure", req, resp)
            claimed: dict[str, int] = {}  # line id -> region index
            region_lines: dict[int, list[str]] = {}
            stats["regions"] += len(out.regions)
            for ri, r in enumerate(out.regions):
                if len(r.bbox) != 4:
                    stats["rejected_unaligned"] += 1
                    continue
                x0, y0, x1, y1 = [v / 1000 for v in r.bbox]
                rb = BBox(x0=min(x0, x1) - params.bbox_pad, y0=min(y0, y1) - params.bbox_pad,
                          x1=max(x0, x1) + params.bbox_pad, y1=max(y0, y1) + params.bbox_pad)
                cand = []
                for ln in page.lines:
                    nb = BBox(x0=ln.bbox.x0 / page.width, y0=1 - ln.bbox.y1 / page.height,
                              x1=ln.bbox.x1 / page.width, y1=1 - ln.bbox.y0 / page.height)
                    if rb.contains_point(nb.cx, nb.cy):
                        cand.append(ln)
                region_lines[ri] = []
                if r.role == "figure":
                    region_lines[ri] = [l.id for l in cand]
                    continue
                if not cand:
                    stats["rejected_unaligned"] += 1
                    continue
                # text check: region's first words must match the beginning of the candidate text
                cand.sort(key=lambda l: (-l.bbox.cy, l.bbox.x0))
                text = _norm(" ".join(l.text for l in cand))
                ts = _norm(r.text_start)
                sim = SequenceMatcher(None, ts, text[: max(len(ts), 1)]).ratio() if ts else 0.0
                if ts and sim < params.min_text_similarity:
                    # allow match anywhere at line starts (VLM may start mid-region)
                    sim = max((SequenceMatcher(None, ts, _norm(l.text)[: len(ts)]).ratio() for l in cand), default=0)
                if sim < params.min_text_similarity:
                    stats["rejected_unaligned"] += 1
                    ir.add_decision(stage="structure", rule="vlm.align.reject", outcome="rejected",
                                    reason=f"region text not grounded (similarity {sim:.2f})",
                                    features={"page": page.index, "role": r.role, "text_start": r.text_start[:40]})
                    continue
                stats["aligned"] += 1
                for l in cand:
                    if l.id not in claimed:
                        claimed[l.id] = ri
                        region_lines[ri].append(l.id)
            lines_by_id = {l.id: l for l in page.lines}
            used_graphics: set[str] = set()
            current_list: Optional[Element] = None
            for ri, r in enumerate(out.regions):
                lids = region_lines.get(ri)
                if lids is None:
                    continue
                sids = [sid for lid in lids for sid in lines_by_id[lid].span_ids]
                if r.role != "list_item":
                    current_list = None
                if r.role in ("header", "footer", "page_number"):
                    if not sids:
                        continue
                    el = new(Role.ARTIFACT, root, artifact=ArtifactInfo(
                        type="Pagination", subtype="Header" if r.role == "header" else "Footer",
                        reason=f"VLM region '{r.role}'"), confidence=r.confidence, provenance=[prov_last])
                    attach(el, sids)
                    stats["artifacts"] += 1
                elif r.role == "figure":
                    x0, y0, x1, y1 = [v / 1000 for v in r.bbox]
                    fb = BBox(x0=x0 * page.width, y0=(1 - y1) * page.height, x1=x1 * page.width, y1=(1 - y0) * page.height)
                    gs = [g for g in page.graphics if g.id not in used_graphics and g.kind != GraphicKind.SHADING and
                          g.bbox.intersection_area(fb) >= 0.5 * max(g.bbox.area, 1e-6)]
                    if not gs:
                        stats["rejected_unaligned"] += 1
                        continue
                    fig = new(Role.FIGURE, root, confidence=r.confidence, provenance=[prov_last],
                              alt=r.alt_text.strip() or None, attributes={"alt_source": "genai:page"})
                    for g in gs:
                        used_graphics.add(g.id)
                        fig.content.append(ContentRef(kind="graphic", ref_id=g.id, page=page.index, seq=seq[0]))
                        seq[0] += 1
                    fig.pages = [page.index]
                    free = [s for s in sids if s not in {x for lid in claimed if claimed[lid] != ri
                                                         for x in lines_by_id[lid].span_ids}]
                    for lid in lids:
                        claimed.setdefault(lid, ri)
                    attach(fig, free)
                    fig.bbox = BBox.union_all([g.bbox for g in gs])
                    stats["figures"] += 1
                elif r.role == "table" and table_lookup is not None:
                    t = table_lookup(page.index, sids)
                    if t is not None:
                        _graft_table(ir, t, root)
                        stats["tables_from_rules"] += 1
                    else:
                        el = new(Role.P, root, confidence=0.4, needs_review=True, provenance=[prov_last],
                                 evidence=[Evidence(kind="vlm_table_without_cells")])
                        attach(el, sids)
                elif r.role == "list_item":
                    if current_list is None:
                        current_list = new(Role.L, root, provenance=[prov_last], list_info=ListInfo())
                    li = new(Role.LI, current_list, provenance=[prov_last])
                    first = spans[sids[0]] if sids else None
                    if first is not None and _marker(first.text + " x"):
                        lbl = new(Role.LBL, li)
                        attach(lbl, [sids[0]])
                        sids = sids[1:]
                    body = new(Role.LBODY, li)
                    attach(body, sids)
                else:
                    role = {"title": Role.H1, "heading": Role.heading(max(1, min(6, r.level or 2))),
                            "caption": Role.CAPTION}.get(r.role, Role.P)
                    el = new(role, root, confidence=r.confidence, provenance=[prov_last],
                             evidence=[Evidence(kind="vlm_region", value=r.role)])
                    attach(el, sids)
            # unclaimed lines: keep (never drop text), positioned geometrically, flagged
            rest = [l for l in page.lines if l.id not in claimed]
            if rest:
                stats["lines_unclaimed"] += len(rest)
                el = new(Role.P, root, confidence=0.2, needs_review=True,
                         provenance=[Provenance(stage="structure", adapter=self.name, method="fallback:unclaimed-lines")])
                attach(el, [sid for l in rest for sid in l.span_ids])
            for g in page.graphics:
                if g.id not in used_graphics and not _graphic_owned(ir, g.id):
                    a = new(Role.ARTIFACT, root, artifact=ArtifactInfo(type="Layout", reason="not identified as figure by VLM"))
                    a.content.append(ContentRef(kind="graphic", ref_id=g.id, page=page.index, seq=seq[0]))
                    seq[0] += 1
                    a.pages = [page.index]
        prov = prov_last or Provenance(stage="structure", adapter=self.name, method="normalisation")
        normalize_heading_levels(ir, prov)
        regroup_sections(ir, prov)
        assign_reading_order(ir)
        if stats["lines_unclaimed"]:
            ir.add_issue("structure.vlm_unclaimed_lines", f"{stats['lines_unclaimed']} text lines were not covered by "
                         "aligned VLM regions; kept as low-confidence P", Severity.WARNING, stage="structure",
                         requirement_ids=["PER-09"])
        status = StageStatus.OK if stats["rejected_unaligned"] == 0 else StageStatus.PARTIAL
        return StageResult(ir=ir, status=status, counts=stats, usage=_usage(gw, start),
                           summary=", ".join(f"{k}={v}" for k, v in stats.items()))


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
            if not t.pages or t.pages[0] != page:
                continue
            tspans = {r.ref_id for d in _subtree(tmp, t.id) for r in tmp.elements[d].content}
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


# ---------------------------------------------------------------------------
# GenAI semantic evaluation (validate) - separate evaluator role
# ---------------------------------------------------------------------------


class EvalCriterion(BaseModel):
    criterion: Literal["alt_text", "reading_order", "headings", "figure_captions", "tables", "lists"]
    applicable: bool
    score: int = Field(ge=0, le=3)
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(max_length=3000)


class EvalOut(BaseModel):
    criteria: list[EvalCriterion]


class SemanticEvalParams(AdapterParams):
    role: Literal["evaluator_vlm", "evaluator_llm"] = "evaluator_vlm"
    max_pages: int = 4
    render_px: int = 1100
    max_structure_chars: int = 12000
    repeats: int = 1


CRIT_REQ = {"alt_text": ["PER-02", "PER-01"], "reading_order": ["PER-09"], "headings": ["PER-08", "OPE-06"],
            "figure_captions": ["PER-07", "PER-01"], "tables": ["PER-13"], "lists": ["PER-11"]}


class GenAISemanticEvaluator(StageAdapter):
    name = "genai_semantic_eval"
    stage = Stage.VALIDATE
    version = "1.0"
    description = "Independent GenAI evaluator (0-3 rubric) over page images + the output PDF's logical structure."
    requires = ("evaluator_vlm",)
    uses_genai = True
    deterministic = False
    Params = SemanticEvalParams

    def run(self, ir, ctx, params: SemanticEvalParams) -> StageResult:  # type: ignore[override]
        from pdfa11y.adapters.validation.ground_truth import extract_logical_structure
        from pdfa11y.adapters.validation.stage_adapters import _record, target_pdf
        import pikepdf
        gw = _gateway(ctx)
        start = len(gw.ledger)
        pdf = target_pdf(ctx)
        s = extract_logical_structure(pdf)
        alts = []
        with pikepdf.open(pdf) as doc:
            root = doc.Root.get("/StructTreeRoot")
            if root is not None:
                stack = [root.get("/K")]
                while stack:
                    k = stack.pop()
                    if isinstance(k, pikepdf.Array):
                        stack.extend(list(k))
                    elif isinstance(k, pikepdf.Dictionary) and k.get("/Type") not in (pikepdf.Name.MCR, pikepdf.Name.OBJR):
                        if k.get("/S") == pikepdf.Name.Figure:
                            alts.append(str(k.get("/Alt", "")) or "(no alt)")
                        stack.append(k.get("/K"))
            npages = len(doc.pages)
        structure = ("Headings (in tag order): " + "; ".join(f"H{h['level']}: {h['text'][:80]}" for h in s["headings"]) +
                     "\nFigure alt texts (tag order): " + " | ".join(a[:300] for a in alts) +
                     "\nRole counts: " + ", ".join(f"{k}={v}" for k, v in sorted(s["roles"].items())) +
                     "\nTagged text sequence (reading order):\n" + "\n".join(f"- {t[:160]}" for t in s["sequence"]))
        structure = structure[: params.max_structure_chars]
        images = []
        for pi in range(min(npages, params.max_pages)):
            images.append(AIImage(render_page_png(pdf, pi, max_px=params.render_px)[0], label=f"Page {pi + 1}:"))
        req = AIRequest(purpose="semantic_eval", system=P.EVAL_SYSTEM, schema=P.EVAL_SCHEMA,
                        user_text=P.fence(structure) + f"\nScore all criteria: {', '.join(P.EVAL_CRITERIA)}. "
                        f"Only the first {len(images)} of {npages} pages are shown as images.",
                        images=images if params.role == "evaluator_vlm" else [], max_tokens=6000,
                        prompt_version=P.EVAL_VERSION)
        checks = []
        runs = []
        for rep in range(params.repeats):
            out, resp = gw.call(params.role, req, EvalOut, stage="validate")
            runs.append({c.criterion: c.score for c in out.criteria if c.applicable})
            if rep == 0:
                first = (out, resp)
        out, resp = first
        rem = {e.get("model") for e in gw.ledger[:start] if e["role"] in ("llm", "vlm")}
        same_model = resp.model in rem
        for c in out.criteria:
            scores = [r[c.criterion] for r in runs if c.criterion in r]
            var = (max(scores) - min(scores)) if len(scores) > 1 else 0
            if not c.applicable:
                st = CheckStatus.NOT_APPLICABLE
            else:
                st = CheckStatus.PASS if c.score >= 2 else (CheckStatus.WARNING if c.score == 1 else CheckStatus.FAIL)
            checks.append(CheckResult(
                check_id=f"G-{c.criterion}", title=f"GenAI semantic judgement: {c.criterion}",
                requirement_ids=CRIT_REQ[c.criterion], method=f"genai:{resp.provider}/{resp.model}", status=st,
                applicable=c.applicable, severity="warning", score=float(sum(scores) / len(scores)) if scores and c.applicable else None,
                confidence=c.confidence, evidence=[c.rationale[:400]],
                measured={"scores": scores, "range": var, "same_model_as_remediation": same_model,
                          "prompt": f"{P.EVAL_VERSION}:{req.prompt_hash()}"},
                failure_kind="inconclusive" if c.confidence < 0.5 else None))
        _record(ctx, "genai_semantic", checks, {"ran": True, "model": f"{resp.provider}/{resp.model}",
                                                "repeats": params.repeats, "same_model_as_remediation": same_model,
                                                "usage": _usage(gw, start)})
        return StageResult(ir=ir, status=StageStatus.OK, usage=_usage(gw, start),
                           summary=" ".join(f"{c.criterion}={c.score if c.applicable else 'n/a'}" for c in out.criteria))
