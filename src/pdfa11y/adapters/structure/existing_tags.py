"""Stage 3 alternative - reuse a usable pre-existing structure tree.

The proposed structure starts as a copy of the original (grounded via MCIDs ->
spans in the layout stage).  Later stages may improve it (alt text, language,
role fixes); the writer applies those changes in ``preserve`` mode without
rewriting content streams.
"""

from __future__ import annotations

from typing import Optional

from pdfa11y.ir.models import DocumentIR, Evidence, Provenance, Role, Severity
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus


class ExistingTagsParams(AdapterParams):
    require_usable: bool = True
    improve_roles: bool = True  # upgrade generic roles where rule-based analysis matches the same MCID content
    min_overlap: float = 0.95
    decorative_min_confidence: float = 0.8  # convert existing Figure tags to artifacts only above this


class ExistingTagsStructure(StageAdapter):
    name = "existing_tags"
    stage = Stage.STRUCTURE
    version = "1.0"
    description = "Adopts the document's existing (validated) structure tree as the proposed structure."
    Params = ExistingTagsParams

    def run(self, ir: Optional[DocumentIR], ctx, params: ExistingTagsParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        if not ir.original_elements:
            return StageResult(ir=ir, status=StageStatus.FAILED, summary="document has no existing structure tree")
        if params.require_usable and not ir.tagging.usable:
            return StageResult(ir=ir, status=StageStatus.FAILED,
                               summary=f"existing structure not usable: {ir.tagging.problems[:3]}")
        ir.elements = {k: v.model_copy(deep=True) for k, v in ir.original_elements.items()}
        ir.root_id = ir.original_root_id
        for el in ir.elements.values():
            el.provenance.append(Provenance(stage="structure", adapter=self.name, adapter_version=self.version,
                                            method="copy:existing-structure"))
            el.source_adapter = self.name
        order = 0
        for el, _ in ir.walk():
            el.reading_order = order
            order += 1
        # content not covered by the existing tree is reported (preserve mode does not rewrite streams)
        covered = {r.ref_id for e in ir.elements.values() for r in e.content}
        uncovered = sum(1 for p in ir.pages for s in p.spans if s.id not in covered and s.existing_mcid is None)
        if uncovered:
            ir.add_issue("structure.untagged_in_existing", f"{uncovered} text spans are outside the existing tree",
                         Severity.WARNING, stage="structure", requirement_ids=["PER-06"])
        improved = self._improve(ir, ctx, params) if params.improve_roles else {}
        empty_figs = [e.id for e in ir.elements.values() if e.role == Role.FIGURE and not e.alt]
        for eid in empty_figs:
            ir.elements[eid].evidence.append(Evidence(kind="existing_figure_without_alt"))
        return StageResult(ir=ir, status=StageStatus.OK,
                           summary=f"adopted {len(ir.elements) - 1} existing elements; {len(empty_figs)} figures lack /Alt; "
                                   f"improvements={improved}",
                           counts={"elements": len(ir.elements) - 1, "figures_without_alt": len(empty_figs),
                                   "uncovered_spans": uncovered, **improved})

    def _improve(self, ir: DocumentIR, ctx, params: ExistingTagsParams) -> dict[str, int]:
        """Compare with an independent rule-based analysis; change only generic roles whose content
        (via MCIDs) is exactly the content of a rule-based heading/caption.  Never touches specific roles."""
        import copy
        from pdfa11y.adapters.structure.rule_based import RuleBasedStructure, RuleStructureParams
        probe = copy.deepcopy(ir)
        probe.elements, probe.root_id = {}, None
        RuleBasedStructure().run(probe, ctx, RuleStructureParams(sections=False))
        generic = {Role.P, Role.SPAN, Role.DIV}
        by_spans: dict[frozenset, str] = {}
        for e in ir.elements.values():
            spans = frozenset(r.ref_id for r in e.content if r.kind == "span")
            if spans:
                by_spans.setdefault(spans, e.id)
        counts = {"roles_upgraded": 0, "alt_from_caption": 0, "decorative_existing_figures": 0}
        prov = Provenance(stage="structure", adapter=self.name, adapter_version=self.version,
                          method="rule-comparison:exact-mcid-content")
        for r in probe.elements.values():
            rspans = frozenset(c.ref_id for c in r.content if c.kind == "span")
            if r.role.heading_level or r.role == Role.CAPTION:
                eid = by_spans.get(rspans)
                if eid is None:
                    continue
                el = ir.elements[eid]
                if el.role in generic and el.role != r.role:
                    el.evidence.append(Evidence(kind="existing_role_upgrade", value={"from": el.role.value, "to": r.role.value}))
                    el.role = r.role
                    el.heading_level = r.role.heading_level
                    el.confidence = 0.8
                    el.provenance.append(prov)
                    counts["roles_upgraded"] += 1
            elif r.role == Role.FIGURE:
                rg = {c.ref_id for c in r.content if c.kind == "graphic"}
                for e in ir.elements.values():
                    if e.role == Role.FIGURE and rg & {c.ref_id for c in e.content if c.kind == "graphic"} and not e.alt:
                        cap = probe.elements.get(r.caption_id) if r.caption_id else None
                        if cap is not None and cap.text:
                            e.alt = cap.text.strip()
                            e.attributes["alt_source"] = "caption"
                            e.needs_review = True
                            e.provenance.append(prov)
                            counts["alt_from_caption"] += 1
            elif r.role == Role.ARTIFACT and rspans and r.artifact is not None and r.artifact.type == "Pagination" \
                    and r.confidence >= params.decorative_min_confidence:
                eid = by_spans.get(rspans)
                el = ir.elements.get(eid) if eid else None
                if el is not None and el.role in generic and not el.children:
                    el.attributes["convert_to_artifact"] = True
                    el.role = Role.ARTIFACT
                    el.artifact = r.artifact
                    el.provenance.append(prov)
                    el.evidence.append(Evidence(kind="existing_pagination_artifact", detail=r.artifact.reason))
                    counts["converted_to_artifact"] = counts.get("converted_to_artifact", 0) + 1
            elif r.role == Role.ARTIFACT and r.decorative:
                rg = {c.ref_id for c in r.content if c.kind == "graphic"}
                for e in ir.elements.values():
                    if e.role == Role.FIGURE and not e.alt and \
                            rg & {c.ref_id for c in e.content if c.kind == "graphic"} and \
                            all(c.kind == "graphic" for c in e.content):
                        counts["decorative_existing_figures"] += 1
                        reason = r.artifact.reason if r.artifact else "decorative"
                        e.evidence.append(Evidence(kind="existing_figure_decorative", detail=reason))
                        if r.confidence >= params.decorative_min_confidence:
                            e.attributes["convert_to_artifact"] = True
                            e.role = Role.ARTIFACT
                            from pdfa11y.ir.models import ArtifactInfo
                            e.artifact = r.artifact or ArtifactInfo(type="Layout", reason=reason)
                            e.decorative = True
                            e.provenance.append(prov)
                            counts["converted_to_artifact"] = counts.get("converted_to_artifact", 0) + 1
                        else:
                            ir.add_issue("structure.existing_decorative_figure", f"existing Figure {e.id} may be "
                                         f"decorative ({reason}); left unchanged (low confidence)", Severity.WARNING,
                                         stage="structure", element_id=e.id, requirement_ids=["PER-03"])
        return counts
