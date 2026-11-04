"""Validation rules for the IR (structural invariants, not accessibility checks)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .models import CONTAINER_ROLES, DocumentIR, Role


@dataclass
class IRValidationResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def raise_if_invalid(self) -> None:
        if self.errors:
            raise IRValidationError(self.errors)


class IRValidationError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("IR validation failed: " + "; ".join(errors[:10]) + (" ..." if len(errors) > 10 else ""))


def validate_ir(doc: DocumentIR, tolerance: float = 2.0) -> IRValidationResult:
    res = IRValidationResult()
    n_pages = len(doc.pages)
    if doc.source.page_count != n_pages and n_pages:
        res.errors.append(f"source.page_count={doc.source.page_count} but {n_pages} pages in IR")

    # --- unique ids across primitives -----------------------------------
    ids: Counter[str] = Counter()
    for p in doc.pages:
        if not (0 <= p.index < max(n_pages, 1)):
            res.errors.append(f"page index {p.index} out of range")
        for coll in (p.spans, p.graphics, p.annotations, p.lines, p.regions):
            for o in coll:
                ids[o.id] += 1
                if getattr(o, "page", p.index) != p.index:
                    res.errors.append(f"{o.id}: page attribute {o.page} != containing page {p.index}")
        for s in p.spans:
            b = s.bbox
            if b.x1 < b.x0 or b.y1 < b.y0:
                res.errors.append(f"span {s.id}: inverted bbox")
            if b.x0 < -tolerance - p.width or b.x1 > 2 * p.width + tolerance:
                res.warnings.append(f"span {s.id}: bbox far outside page")
            if s.char_end <= s.char_start:
                res.errors.append(f"span {s.id}: empty char range")
            if not (0 <= s.op_index < max(p.content_op_count, 1)):
                res.errors.append(f"span {s.id}: op_index {s.op_index} outside content ({p.content_op_count} ops)")
        for g in p.graphics:
            if g.op_end < g.op_start:
                res.errors.append(f"graphic {g.id}: op_end < op_start")
    for k, c in ids.items():
        if c > 1:
            res.errors.append(f"duplicate primitive id {k}")
    for eid in doc.elements:
        if eid in ids:
            res.errors.append(f"element id {eid} collides with primitive id")

    # --- element tree ----------------------------------------------------
    _validate_tree(doc, res, original=False)
    if doc.original_elements:
        _validate_tree(doc, res, original=True)
    return res


def _validate_tree(doc: DocumentIR, res: IRValidationResult, original: bool) -> None:
    elements = doc.original_elements if original else doc.elements
    root_id = doc.original_root_id if original else doc.root_id
    label = "original" if original else "proposed"
    if not elements:
        return
    if root_id is None or root_id not in elements:
        res.errors.append(f"{label}: root element missing")
        return
    n_pages = len(doc.pages)
    spans = doc.span_index()
    graphics = doc.graphic_index()
    annots = doc.annotation_index()

    # parent/child consistency
    for eid, el in elements.items():
        if el.id != eid:
            res.errors.append(f"{label}: element key {eid} != id {el.id}")
        for cid in el.children:
            if cid not in elements:
                res.errors.append(f"{label}: {eid} has unknown child {cid}")
            elif elements[cid].parent_id != eid:
                res.errors.append(f"{label}: child {cid} parent_id={elements[cid].parent_id} != {eid}")
        if el.parent_id is not None:
            par = elements.get(el.parent_id)
            if par is None:
                res.errors.append(f"{label}: {eid} has unknown parent {el.parent_id}")
            elif eid not in par.children:
                res.errors.append(f"{label}: {eid} not listed among children of {el.parent_id}")
        elif eid != root_id:
            res.errors.append(f"{label}: orphan element {eid} (no parent, not root)")
        for pg in el.pages:
            if not (0 <= pg < n_pages):
                res.errors.append(f"{label}: {eid} references invalid page {pg}")

    # acyclicity + reachability
    seen: set[str] = set()
    stack = [(root_id, ())]
    while stack:
        eid, path = stack.pop()
        if eid in path:
            res.errors.append(f"{label}: cycle detected at {eid}")
            continue
        if eid in seen:
            res.errors.append(f"{label}: element {eid} reachable twice (DAG, not tree)")
            continue
        seen.add(eid)
        for cid in elements[eid].children:
            if cid in elements:
                stack.append((cid, path + (eid,)))
    unreachable = set(elements) - seen
    if unreachable:
        res.errors.append(f"{label}: {len(unreachable)} unreachable elements, e.g. {sorted(unreachable)[:3]}")

    if original:
        return  # original structure may reference MCIDs rather than spans

    # content refs resolve and are exclusive
    owner: dict[str, str] = {}
    for eid, el in elements.items():
        for ref in el.content:
            idx = {"span": spans, "graphic": graphics, "annotation": annots}[ref.kind]
            obj = idx.get(ref.ref_id)
            if obj is None:
                res.errors.append(f"{eid}: unresolved {ref.kind} ref {ref.ref_id}")
                continue
            if obj.page != ref.page:
                res.errors.append(f"{eid}: ref {ref.ref_id} page {ref.page} != object page {obj.page}")
            if ref.kind != "annotation":
                prev = owner.get(ref.ref_id)
                if prev is not None and prev != eid:
                    res.errors.append(f"content {ref.ref_id} owned by both {prev} and {eid}")
                owner[ref.ref_id] = eid
        if el.role in CONTAINER_ROLES and el.content and el.role not in (Role.LI,):
            res.warnings.append(f"{eid}: container role {el.role.value} directly owns content")
        if el.role == Role.ARTIFACT and el.children:
            res.errors.append(f"{eid}: artifact element must not have children")

    # reading order: unique among non-artifact elements that have it
    ro = [e.reading_order for e in elements.values() if e.reading_order is not None and e.role != Role.ARTIFACT]
    dup = [k for k, c in Counter(ro).items() if c > 1]
    if dup:
        res.errors.append(f"duplicate reading_order values: {dup[:5]}")

    # tables
    for eid, el in elements.items():
        if el.role == Role.TABLE:
            cells = [elements[c] for r in _desc(elements, eid) for c in [r] if elements[c].role in (Role.TH, Role.TD)]
            if el.table_shape:
                nr, nc = el.table_shape
                for c in cells:
                    if c.table_cell is None:
                        res.errors.append(f"table {eid}: cell {c.id} lacks table_cell info")
                        continue
                    tc = c.table_cell
                    if tc.row < 0 or tc.col < 0 or tc.row + tc.row_span > nr or tc.col + tc.col_span > nc:
                        res.errors.append(f"table {eid}: cell {c.id} ({tc.row},{tc.col}) span outside {nr}x{nc}")
                    for hid in tc.header_ids:
                        if hid not in elements or elements[hid].role != Role.TH:
                            res.errors.append(f"table {eid}: cell {c.id} header ref {hid} is not a TH")
        if el.caption_id and el.caption_id not in elements:
            res.errors.append(f"{eid}: caption_id {el.caption_id} unknown")


def _desc(elements, eid):
    out = []
    stack = list(elements[eid].children)
    while stack:
        c = stack.pop()
        if c in elements:
            out.append(c)
            stack.extend(elements[c].children)
    return out
