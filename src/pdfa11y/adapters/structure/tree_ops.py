"""Element-tree utilities shared by structure adapters."""

from __future__ import annotations

from pdfa11y.ir.models import DocumentIR, Element, Evidence, Provenance, Role


def flatten_sections(ir: DocumentIR) -> None:
    """Replace Sect containers under the root by their children (order preserved)."""
    root = ir.elements[ir.root_id]

    def expand(eid: str) -> list[str]:
        el = ir.elements[eid]
        if el.role != Role.SECT:
            return [eid]
        out: list[str] = []
        for c in el.children:
            out.extend(expand(c))
        del ir.elements[eid]
        return out

    new_children: list[str] = []
    for c in root.children:
        new_children.extend(expand(c))
    for c in new_children:
        ir.elements[c].parent_id = root.id
    root.children = new_children


def normalize_heading_levels(ir: DocumentIR, prov: Provenance) -> int:
    """First heading -> H1, never skip levels. Returns number of changes."""
    changed = 0
    prev = 0
    heads = [e for e, _ in ir.walk() if e.role.heading_level]
    if not heads:
        return 0
    shift = heads[0].role.heading_level - 1
    for e in heads:
        lvl = max(1, e.role.heading_level - shift)
        if lvl > prev + 1:
            lvl = prev + 1
        if lvl != e.role.heading_level:
            e.evidence.append(Evidence(kind="level_normalised", value={"from": e.role.value, "to": f"H{lvl}"}))
            e.role = Role.heading(lvl)
            e.provenance.append(prov)
            changed += 1
        e.heading_level = lvl
        prev = lvl
    return changed


def regroup_sections(ir: DocumentIR, prov: Provenance) -> None:
    """Group flat root children into nested Sect elements by heading level."""
    root = ir.elements[ir.root_id]
    kids = list(root.children)
    root.children = []
    stack: list[tuple[int, Element]] = []
    n = 0
    for cid in kids:
        el = ir.elements[cid]
        if el.role == Role.ARTIFACT:
            root.children.append(cid)
            el.parent_id = root.id
            continue
        lvl = el.role.heading_level
        if lvl:
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            n += 1
            sid = f"{ir.root_id}-sect{n}"
            while sid in ir.elements:
                n += 1
                sid = f"{ir.root_id}-sect{n}"
            parent = stack[-1][1] if stack else root
            sect = Element(id=sid, role=Role.SECT, parent_id=parent.id, source_adapter=prov.adapter, provenance=[prov])
            ir.elements[sid] = sect
            parent.children.append(sid)
            stack.append((lvl, sect))
        parent = stack[-1][1] if stack else root
        el.parent_id = parent.id
        parent.children.append(cid)


def assign_reading_order(ir: DocumentIR) -> None:
    order = 0
    for el, _ in ir.walk():
        if el.role == Role.ARTIFACT:
            el.reading_order = None
            continue
        el.reading_order = order
        order += 1


def resequence_content(ir: DocumentIR) -> None:
    """Renumber ContentRef.seq following the logical tree order (after reordering)."""
    seq = 0
    for el, _ in ir.walk():
        refs = sorted(el.content, key=lambda r: r.seq)
        for r in refs:
            r.seq = seq
            seq += 1
        el.content = refs
