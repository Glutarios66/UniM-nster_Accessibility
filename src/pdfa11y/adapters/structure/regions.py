"""Region-based structure: layout regions from an external detector -> grounded IR elements.

Shared by every detector that returns typed page regions (VLM page structure, Docling, OpenDataLoader,
DocLayout-YOLO). A detector only delivers ``Region`` objects (role, bbox in PDF user space, reading order,
optional level and text). This module

* claims the pdfa11y text lines whose centre lies in a region (the lines are grounded in content-stream operators,
  so nothing the detector says can invent text; region text is only used to *check* the match),
* attaches figures to the graphics they cover, tables to the deterministic cell extractor,
* keeps every unclaimed line (low-confidence P, flagged) - text is never dropped,
* falls back to the rule-based structure for a page the detector could not process (``None`` instead of a list).
"""

from __future__ import annotations

import copy
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

from pdfa11y.adapters.structure.rule_based import RuleBasedStructure, RuleStructureParams, _join, _marker
from pdfa11y.adapters.structure.tree_ops import assign_reading_order, normalize_heading_levels, regroup_sections
from pdfa11y.ir.models import (
    ArtifactInfo, BBox, ContentRef, DocumentIR, Element, Evidence, GraphicKind, ListInfo, Provenance, Role, Severity,
)

ROLES = ("title", "heading", "paragraph", "list_item", "caption", "figure", "table", "header", "footer",
         "page_number", "footnote", "formula", "other")


@dataclass
class Region:
    role: str                      # one of ROLES
    bbox: BBox                     # PDF user space (origin bottom-left, points)
    level: int = 0                 # heading level when known
    text: str = ""                 # text the detector saw (only used to check the match)
    confidence: float = 0.5
    alt: str = ""                  # figure description, if the detector produced one
    group: Optional[str] = None    # list id: consecutive list items with the same group form one list


@dataclass
class RegionParams:
    require_text_match: bool = True   # False for geometry-only detectors (no text output)
    min_text_similarity: float = 0.55
    pad: float = 3.0                  # points added around each region
    use_rule_tables: bool = True
    adapter: str = "regions"
    decision_prefix: str = ""         # prefix of the decision rules (default: adapter name)
    stats: dict = field(default_factory=dict)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"[^\w]+", "", s)


def _subtree(ir: DocumentIR, eid: str) -> list[str]:
    out, stack = [], [eid]
    while stack:
        x = stack.pop()
        out.append(x)
        stack.extend(ir.elements[x].children)
    return out


def _graft(ir: DocumentIR, src: DocumentIR, eid: str, parent: Element, prefix: str) -> None:
    """Copy an element subtree of another IR (same pages/spans) under ``parent``."""
    for x in _subtree(src, eid):
        el = src.elements[x].model_copy(deep=True)
        el.id = prefix + x
        el.children = [prefix + c for c in el.children]
        el.parent_id = parent.id if x == eid else prefix + (el.parent_id or "")
        if el.caption_id:
            el.caption_id = prefix + el.caption_id
        if el.caption_for:
            el.caption_for = prefix + el.caption_for
        if el.table_cell:
            el.table_cell.header_ids = [prefix + h for h in el.table_cell.header_ids]
        ir.elements[el.id] = el
    parent.children.append(prefix + eid)


class _RuleReference:
    """The deterministic structure, computed once: tables for table regions and whole pages as fallback."""

    def __init__(self, ir: DocumentIR, ctx):
        self.ir = copy.deepcopy(ir)
        RuleBasedStructure().run(self.ir, ctx, RuleStructureParams(sections=False))
        self.tables = [e for e in self.ir.elements.values() if e.role == Role.TABLE]

    def table_for(self, page: int, sids: list[str]) -> Optional[str]:
        sset = set(sids)
        for t in self.tables:
            refs = [r for d in _subtree(self.ir, t.id) for r in self.ir.elements[d].content]
            # the Table element itself carries no content and therefore no pages; its page is that of its cells
            first_page = t.pages[0] if t.pages else min((r.page for r in refs), default=None)
            if first_page != page:
                continue
            tspans = {r.ref_id for r in refs}
            if tspans and len(tspans & sset) >= 0.5 * len(tspans):
                return t.id
        return None

    def form_artifacts(self, page: int) -> list[str]:
        """Rule artifacts on ``page`` that hold author-marked /Artifact text inside a form XObject (whether the rule
        pass took it by the author's mark or earlier by a margin-band rule)."""
        sp = self.ir.span_index()
        return [e.id for e in self.ir.elements.values() if e.role == Role.ARTIFACT and page in e.pages
                and any(c.kind == "span" and c.ref_id in sp and sp[c.ref_id].in_form_xobject
                        and sp[c.ref_id].source_artifact for c in e.content)]

    def page_blocks(self, page: int) -> list[str]:
        root = self.ir.elements[self.ir.root_id]
        return [c for c in root.children if self.ir.elements[c].pages and self.ir.elements[c].pages[0] == page]


def attach_links(ir: DocumentIR, root: Element, adapter: str, prov: Provenance, seq: list[int]) -> int:
    """Link annotations -> Link elements (same rule as rule_based.attach_links): inside the one element that owns
    the covered text, otherwise standalone under the root. Without this, links end up as /Annot (PDF/UA-1 7.18.5)."""
    spans = ir.span_index()
    owner: dict[str, Element] = {}
    for el in ir.elements.values():
        for r in el.content:
            if r.kind == "span":
                owner[r.ref_id] = el
    have = {r.ref_id for e in ir.elements.values() for r in e.content if r.kind == "annotation"}
    n = 0
    for page in ir.pages:
        for a in page.annotations:
            if a.subtype != "Link" or a.id in have:
                continue
            inside = [sp for sp in page.spans if a.rect.contains_point(sp.bbox.cx, sp.bbox.cy, tol=1.0)]
            # never inside an artifact (header/footer): artifacts have no children; the Link then stands alone
            owners = {owner[sp.id].id for sp in inside if sp.id in owner and owner[sp.id].role != Role.ARTIFACT}
            if len(owners) == 1 and any(sp.id in owner and owner[sp.id].role == Role.ARTIFACT for sp in inside):
                owners = set()
            n += 1
            if inside and len(owners) == 1:
                parent = ir.elements[owners.pop()]
                link = Element(id=f"rl{n}", role=Role.LINK, parent_id=parent.id, source_adapter=adapter, provenance=[prov],
                               attributes={"uri": a.uri, "dest": a.dest})
                ids = {sp.id for sp in inside}
                moved = [r for r in parent.content if r.ref_id in ids]
                parent.content = [r for r in parent.content if r.ref_id not in ids]
                link.content = moved + [ContentRef(kind="annotation", ref_id=a.id, page=page.index,
                                                   seq=moved[0].seq if moved else 0)]
                link.text = _join([spans[r.ref_id] for r in moved])
                parent.children.append(link.id)
            else:
                link = Element(id=f"rl{n}", role=Role.LINK, parent_id=root.id, source_adapter=adapter, provenance=[prov],
                               attributes={"uri": a.uri, "dest": a.dest}, confidence=0.5, needs_review=True)
                link.content = [ContentRef(kind="annotation", ref_id=a.id, page=page.index, seq=seq[0])]
                seq[0] += 1
                root.children.append(link.id)
            link.pages = [page.index]
            link.bbox = a.rect
            ir.elements[link.id] = link
    return n


def build_from_regions(ir: DocumentIR, ctx, regions: dict[int, Optional[list[Region]]], params: RegionParams,
                       prov: Provenance) -> dict:
    spans = ir.span_index()
    ir.elements = {}
    root = Element(id="r-root", role=Role.DOCUMENT, source_adapter=params.adapter)
    ir.elements[root.id] = root
    ir.root_id = root.id
    n = [0]
    seq = [0]
    stats = {"pages": 0, "pages_fallback_rules": 0, "regions": 0, "aligned": 0, "rejected_unaligned": 0,
             "lines_unclaimed": 0, "figures": 0, "artifacts": 0, "tables_from_rules": 0}
    ref: list[Optional[_RuleReference]] = [None]

    def rules() -> _RuleReference:
        if ref[0] is None:
            ref[0] = _RuleReference(ir_snapshot, ctx)
        return ref[0]

    ir_snapshot = copy.deepcopy(ir)  # pages/spans only (elements are rebuilt here)

    def new(role: Role, parent: Element, **kw) -> Element:
        n[0] += 1
        el = Element(id=f"r{n[0]}", role=role, parent_id=parent.id, source_adapter=params.adapter, **kw)
        ir.elements[el.id] = el
        parent.children.append(el.id)
        return el

    owned: set[str] = set()  # spans already given to an element (each span has exactly one owner)

    def attach(el: Element, span_ids: list[str]) -> None:
        for sid in span_ids:
            owned.add(sid)
            s = spans[sid]
            el.content.append(ContentRef(kind="span", ref_id=sid, page=s.page, seq=seq[0]))
            seq[0] += 1
            if s.page not in el.pages:
                el.pages.append(s.page)
        sp = [spans[r.ref_id] for r in el.content if r.kind == "span"]
        el.text = _join(sp)
        el.bbox = BBox.union_all([s.bbox for s in sp])

    def graphic_owned(gid: str) -> bool:
        return any(r.ref_id == gid for e in ir.elements.values() for r in e.content)

    for page in ir.pages:
        stats["pages"] += 1
        regs = regions.get(page.index, [])
        if regs is None:
            # the detector failed on this page: rule-based structure for it (never abort the document)
            stats["pages_fallback_rules"] += 1
            r = rules()
            for b in r.page_blocks(page.index):
                _graft(ir, r.ir, b, root, f"rf{page.index}-")
            ir.add_issue("structure.region_page_fallback", f"page {page.index + 1}: {params.adapter} returned no "
                         "result; rule-based structure used for this page", Severity.WARNING, stage="structure",
                         page=page.index)
            continue
        claimed: dict[str, int] = {}
        region_lines: dict[int, list[str]] = {}
        stats["regions"] += len(regs)
        for ri, r in enumerate(regs):
            rb = BBox(x0=r.bbox.x0 - params.pad, y0=r.bbox.y0 - params.pad, x1=r.bbox.x1 + params.pad, y1=r.bbox.y1 + params.pad)
            cand = [ln for ln in page.lines if rb.contains_point(ln.bbox.cx, ln.bbox.cy)]
            region_lines[ri] = []
            if r.role == "figure":
                region_lines[ri] = [ln.id for ln in cand]
                continue
            if not cand:
                stats["rejected_unaligned"] += 1
                continue
            cand.sort(key=lambda ln: (-ln.bbox.cy, ln.bbox.x0))
            if params.require_text_match and r.text.strip():
                text = _norm(" ".join(ln.text for ln in cand))
                ts = _norm(r.text)[:80]
                sim = SequenceMatcher(None, ts, text[: max(len(ts), 1)]).ratio()
                if sim < params.min_text_similarity:
                    sim = max((SequenceMatcher(None, ts[:30], _norm(ln.text)[:30]).ratio() for ln in cand), default=0)
                if sim < params.min_text_similarity:
                    stats["rejected_unaligned"] += 1
                    ir.add_decision(stage="structure", rule=f"{params.decision_prefix or params.adapter}.align.reject", outcome="rejected",
                                    reason=f"region text not grounded (similarity {sim:.2f})",
                                    features={"page": page.index, "role": r.role, "text": r.text[:40]})
                    continue
            stats["aligned"] += 1
            for ln in cand:
                if ln.id not in claimed:
                    claimed[ln.id] = ri
                    region_lines[ri].append(ln.id)
        lines_by_id = {ln.id: ln for ln in page.lines}
        # tables first: a matched rule table owns all of its cell spans, also those outside the detector's box
        # (the match needs only >= 50 % overlap); no other region may claim them, otherwise content has two owners
        table_of: dict[int, str] = {}
        table_spans: set[str] = set()
        if params.use_rule_tables:
            for ri, r in enumerate(regs):
                if r.role != "table" or region_lines.get(ri) is None:
                    continue
                tid = rules().table_for(page.index, [sid for lid in region_lines[ri] for sid in lines_by_id[lid].span_ids])
                if tid is None:
                    continue
                tsp = {c.ref_id for d in _subtree(rules().ir, tid) for c in rules().ir.elements[d].content
                       if c.kind == "span"}
                if tsp & table_spans:
                    continue  # the same rule table matched twice; the first region keeps it
                table_of[ri] = tid
                table_spans |= tsp
        # text the author marked as /Artifact inside a form XObject: a form Do is one unsplittable unit, so giving
        # part of it to a tagged region nests an Artifact inside tagged content (PDF/UA-1 7.1-1/-2). The rule pass
        # (rule_based.py, "rule:source-artifact-in-form") already honours the mark; take its artifacts over
        # (regression 2026-11-08: Erstsemester, veraPDF 7.1-1/-2 in every VLM run, none in the rule runs).
        if any(s.in_form_xobject and s.source_artifact for s in page.spans):
            for aid in rules().form_artifacts(page.index):
                asp = {c.ref_id for c in rules().ir.elements[aid].content if c.kind == "span"}
                if not asp or asp & table_spans:
                    continue
                _graft(ir, rules().ir, aid, root, f"ra{page.index}-")
                table_spans |= asp  # reserved like table spans: no region may claim them
                owned |= asp
                stats["artifacts"] += 1
                stats["form_artifacts_from_rules"] = stats.get("form_artifacts_from_rules", 0) + 1
        used_graphics: set[str] = set()
        current_list: Optional[Element] = None
        current_group: Optional[str] = None
        for ri, r in enumerate(regs):
            lids = region_lines.get(ri)
            if lids is None:
                continue
            sids = [sid for lid in lids for sid in lines_by_id[lid].span_ids if sid not in table_spans]
            if r.role != "list_item":
                current_list, current_group = None, None
            ev = [Evidence(kind=f"{params.adapter}_region", value=r.role)]
            if r.role in ("header", "footer", "page_number"):
                if not sids:
                    continue
                el = new(Role.ARTIFACT, root, artifact=ArtifactInfo(
                    type="Pagination", subtype="Header" if r.role == "header" else "Footer",
                    reason=f"{params.adapter} region '{r.role}'"), confidence=r.confidence, provenance=[prov])
                attach(el, sids)
                stats["artifacts"] += 1
            elif r.role == "figure":
                fb = r.bbox
                gs = [g for g in page.graphics if g.id not in used_graphics and g.kind != GraphicKind.SHADING and
                      g.bbox.intersection_area(fb) >= 0.5 * max(g.bbox.area, 1e-6)]
                if not gs:
                    stats["rejected_unaligned"] += 1
                    continue
                fig = new(Role.FIGURE, root, confidence=r.confidence, provenance=[prov], evidence=ev,
                          alt=r.alt.strip() or None, attributes={"alt_source": params.adapter} if r.alt.strip() else {})
                for g in gs:
                    used_graphics.add(g.id)
                    fig.content.append(ContentRef(kind="graphic", ref_id=g.id, page=page.index, seq=seq[0]))
                    seq[0] += 1
                fig.pages = [page.index]
                taken = {x for lid, o in claimed.items() if o != ri for x in lines_by_id[lid].span_ids}
                for lid in lids:
                    claimed.setdefault(lid, ri)
                attach(fig, [s for s in sids if s not in taken])
                fig.bbox = BBox.union_all([g.bbox for g in gs])
                stats["figures"] += 1
            elif r.role == "table" and params.use_rule_tables:
                tid = table_of.get(ri)
                if tid is not None:
                    _graft(ir, rules().ir, tid, root, f"rt{ri}p{page.index}-")
                    owned.update(c.ref_id for d in _subtree(rules().ir, tid) for c in rules().ir.elements[d].content
                                 if c.kind == "span")
                    stats["tables_from_rules"] += 1
                elif not sids:
                    continue
                else:
                    el = new(Role.P, root, confidence=0.4, needs_review=True, provenance=[prov],
                             evidence=ev + [Evidence(kind="table_without_cells")])
                    attach(el, sids)
            elif r.role == "list_item":
                if current_list is None or (r.group is not None and r.group != current_group):
                    current_list = new(Role.L, root, provenance=[prov], list_info=ListInfo())
                    current_group = r.group
                li = new(Role.LI, current_list, provenance=[prov])
                first = spans[sids[0]] if sids else None
                if first is not None and _marker(first.text + " x"):
                    lbl = new(Role.LBL, li)
                    attach(lbl, [sids[0]])
                    sids = sids[1:]
                body = new(Role.LBODY, li)
                attach(body, sids)
            else:
                role = {"title": Role.H1, "heading": Role.heading(max(1, min(6, r.level or 2))),
                        "caption": Role.CAPTION}.get(r.role, Role.P)  # formula -> P: Formula needs Alt (PDF/UA-1 7.7)
                if not sids:
                    continue
                el = new(role, root, confidence=r.confidence, provenance=[prov], evidence=ev)
                attach(el, sids)
                if r.role == "formula":
                    el.attributes["region_role"] = "formula"  # for formula_recognition(detector=structure)
        rest = [ln for ln in page.lines if any(sid not in owned for sid in ln.span_ids)]
        if rest:
            stats["lines_unclaimed"] += len(rest)
            el = new(Role.P, root, confidence=0.2, needs_review=True,
                     provenance=[Provenance(stage="structure", adapter=params.adapter, method="fallback:unclaimed-lines")])
            attach(el, [sid for ln in rest for sid in ln.span_ids if sid not in owned])
        for g in page.graphics:
            if g.id not in used_graphics and not graphic_owned(g.id):
                a = new(Role.ARTIFACT, root, artifact=ArtifactInfo(type="Layout", reason=f"not identified as figure by {params.adapter}"))
                a.content.append(ContentRef(kind="graphic", ref_id=g.id, page=page.index, seq=seq[0]))
                seq[0] += 1
                a.pages = [page.index]
    stats["links"] = attach_links(ir, root, params.adapter, prov, seq)
    normalize_heading_levels(ir, prov)
    regroup_sections(ir, prov)
    assign_reading_order(ir)
    if stats["lines_unclaimed"]:
        ir.add_issue(f"structure.{params.adapter}_unclaimed_lines", f"{stats['lines_unclaimed']} text lines were not "
                     f"covered by aligned {params.adapter} regions; kept as low-confidence P", Severity.WARNING,
                     stage="structure", requirement_ids=["PER-09"])
    return stats
