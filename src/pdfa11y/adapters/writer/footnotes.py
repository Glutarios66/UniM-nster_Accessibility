"""Footnotes: Lbl for the note number and a Link from the reference mark to the note (preserve mode).

PAC (and PDF/UA-2 8.2.5.14, ISO/TS 32005) expect
* the number at the start of a footnote to be tagged ``Lbl`` inside the Note,
* the reference mark in the body text (superscript "1") to be a ``Link`` to the Note, with ``/Ref`` in both
  directions (referring element -> Note, Note -> referring element).

Word writes the number and the note text into one marked-content sequence, and the body mark into the sequence of
its paragraph. This module isolates exactly one text-showing operator into its own marked-content sequence (only
when that operator shows nothing but the number; otherwise nothing is changed and the case is counted). Marked
content never crosses q/Q or BT/ET (same rule as the content tagger). Rendering is unchanged: only BDC/EMC are
moved and an invisible Link annotation (no border, no appearance) is added.

A Note element that holds several footnotes (one P per number) is split into one Note per footnote.
"""

from __future__ import annotations

import re
import statistics
from collections import defaultdict
from typing import Any, Optional

import pikepdf

from pdfa11y.adapters.layout.grounded import INLINE_IMAGE_OP, PATH_CONSTRUCT_OPS, PATH_PAINT_OPS, TEXT_SHOW_OPS
from pdfa11y.adapters.writer.ua_fixups import _is_se, _kids_raw, _parent_tree_nums, _set_kids
from pdfa11y.ir.models import DocumentIR, Role, TextSpan

N = pikepdf.Name
PAINT = TEXT_SHOW_OPS | PATH_PAINT_OPS | {"Do", "sh", INLINE_IMAGE_OP}
BOUNDARY = {"q", "Q", "BT", "ET", "BX", "EX"}
NUM_RE = re.compile(r"\d{1,3}")


class _Pages:
    """Parsed content and ParentTree arrays per page; written back once at the end."""

    def __init__(self, pdf, stroot, src=None):
        self.pdf = pdf
        self.src = src  # the unmodified input: op indices of the IR refer to it
        self.src_ops: dict[int, list] = {}
        self.ops: dict[int, list] = {}
        self.dirty: set[int] = set()
        nums = _parent_tree_nums(stroot)
        self.pt = {int(nums[i]): nums[i + 1] for i in range(0, len(nums) - 1, 2)}
        self.next_mcid: dict[int, int] = {}
        self.pending: dict[int, tuple] = {}  # page -> (start, end, new ops) of an isolation not yet committed

    def page_ops(self, pi: int) -> list:
        if pi not in self.ops:
            self.ops[pi] = list(pikepdf.parse_content_stream(self.pdf.pages[pi]))
        return self.ops[pi]

    def source_ops(self, pi: int) -> list:
        if pi not in self.src_ops:
            self.src_ops[pi] = list(pikepdf.parse_content_stream(self.src.pages[pi])) if self.src is not None \
                else self.page_ops(pi)
        return self.src_ops[pi]

    def array(self, pi: int) -> Optional[pikepdf.Array]:
        sp = self.pdf.pages[pi].obj.get("/StructParents")
        arr = self.pt.get(int(sp)) if sp is not None else None
        return arr if isinstance(arr, pikepdf.Array) else None

    def new_mcid(self, pi: int) -> int:
        if pi not in self.next_mcid:
            hi = -1
            for ins in self.page_ops(pi):
                if str(ins.operator) == "BDC" and len(ins.operands) == 2 and isinstance(ins.operands[1], pikepdf.Dictionary):
                    try:
                        hi = max(hi, int(ins.operands[1].get("/MCID", -1)))
                    except Exception:
                        pass
            arr = self.array(pi)
            self.next_mcid[pi] = max(hi + 1, len(arr) if arr is not None else 0)
        m = self.next_mcid[pi]
        self.next_mcid[pi] += 1
        return m

    def write(self) -> None:
        for pi in self.dirty:
            self.pdf.pages[pi].obj.Contents = self.pdf.make_stream(pikepdf.unparse_content_stream(self.ops[pi]))


def _mcid_of(ins) -> Optional[int]:
    if str(ins.operator) != "BDC" or len(ins.operands) != 2 or not isinstance(ins.operands[1], pikepdf.Dictionary):
        return None
    try:
        return int(ins.operands[1].get("/MCID"))
    except Exception:
        return None


def _isolate(pages: _Pages, ir: DocumentIR, span: TextSpan, special_tag: str) -> Optional[list[tuple[int, bool]]]:
    """Put the operator of ``span`` into its own marked-content sequence (tag ``special_tag``).

    Returns the segments of the former sequence in content order: (mcid, is_special). The first non-special
    segment keeps the original MCID. None when the operator cannot be isolated safely.
    """
    pi, oi, m = span.page, span.op_index, span.existing_mcid
    if m is None or span.in_form_xobject:
        return None
    if any(s.op_index == oi and s.id != span.id for s in ir.pages[pi].spans):
        return None  # the operator also shows other text
    # ordinal of the operator among the text operators of sequence m in the input ...
    src = pages.source_ops(pi)
    if not (0 <= oi < len(src)) or str(src[oi].operator) not in TEXT_SHOW_OPS:
        return None
    sb = _enclosing(src, oi)
    if sb is None or _mcid_of(src[sb]) != m:
        return None
    ordinal = sum(1 for i in range(sb + 1, oi) if str(src[i].operator) in TEXT_SHOW_OPS)
    # ... is the same operator in the written page (preserve mode only adds marks outside tagged content)
    ops = pages.page_ops(pi)
    starts = [i for i, ins in enumerate(ops) if _mcid_of(ins) == m]
    if len(starts) != 1:
        return None
    b = starts[0]
    e = None
    for i in range(b + 1, len(ops)):
        name = str(ops[i].operator)
        if name in ("BDC", "BMC"):
            return None  # nested marked content inside the sequence: not handled
        if name == "EMC":
            e = i
            break
    if e is None:
        return None
    texts = [i for i in range(b + 1, e) if str(ops[i].operator) in TEXT_SHOW_OPS]
    if ordinal >= len(texts) or pikepdf.unparse_content_stream([ops[texts[ordinal]]]) != \
            pikepdf.unparse_content_stream([src[oi]]):
        return None
    oi = texts[ordinal]
    tag = ops[b].operands[0]
    props = ops[b].operands[1]
    # cut points: the special operator, and - if it sits in a text object that lies inside the sequence - that
    # text object's BT/ET, so no marked-content sequence crosses BT/ET. At most 5 segments.
    bt = next((i for i in range(oi - 1, b, -1) if str(ops[i].operator) in ("BT", "ET")), None)
    bt = bt if bt is not None and str(ops[bt].operator) == "BT" else None
    et = next((i for i in range(oi + 1, e) if str(ops[i].operator) in ("BT", "ET")), None)
    et = et if et is not None and str(ops[et].operator) == "ET" else None
    if (bt is None) != (et is None):
        return None

    def seg_of(i: int):
        if i == oi:
            return "S"
        if bt is not None:
            if i in (bt, et):
                return None
            return 0 if i < bt else 1 if i < oi else 2 if i < et else 3
        return 1 if i < oi else 2

    I, Op = pikepdf.ContentStreamInstruction, pikepdf.Operator
    out: list = []
    segs: list[tuple[int, bool]] = []
    cur = None
    used_m = False

    def open_(sid, at: Optional[int] = None) -> None:
        nonlocal cur, used_m
        special = sid == "S"
        if special:
            mc = pages.new_mcid(pi)
            bdc = I([N("/" + special_tag), pikepdf.Dictionary(MCID=mc)], Op("BDC"))
        else:
            if not used_m:
                mc, used_m = m, True
            else:
                mc = pages.new_mcid(pi)
            d = pikepdf.Dictionary({k: v for k, v in props.items() if k != "/MCID"})
            d.MCID = mc
            bdc = I([tag, d], Op("BDC"))
        out.insert(len(out) if at is None else at, bdc)
        segs.append((mc, special))
        cur = sid

    def close() -> None:
        nonlocal cur
        if cur is not None:
            out.append(I([], Op("EMC")))
        cur = None

    # marked content may not start or end inside a path object (ISO 32000-1 8.2, 14.6; PAC: "Operator BDC not
    # allowed in this current state"): a sequence for a path opens before its first construction operator, and a
    # clip-only path ("re W n") does not open one at all
    path_start: Optional[int] = None
    for i in range(b + 1, e):
        ins = ops[i]
        name = str(ins.operator)
        sid = seg_of(i)
        if sid is None:
            close()
            out.append(ins)
            continue
        if cur is not None and sid != cur and path_start is None:
            close()
        if name in PATH_CONSTRUCT_OPS and path_start is None:
            path_start = len(out)
        if name in PAINT and name != "n" and cur is None:
            open_(sid, at=path_start if name in PATH_PAINT_OPS else None)
        out.append(ins)
        if name in PATH_PAINT_OPS:
            path_start = None
    close()
    if not any(sp for _, sp in segs):
        return None
    pages.pending[pi] = (b, e, out)
    return segs


def _commit(pages: "_Pages", pi: int) -> None:
    b, e, out = pages.pending.pop(pi)
    pages.page_ops(pi)[b:e + 1] = out
    pages.dirty.add(pi)


def _discard(pages: "_Pages", pi: int) -> None:
    pages.pending.pop(pi, None)


def _enclosing(ops: list, oi: int) -> Optional[int]:
    """Index of the innermost BDC/BMC that is open at operator ``oi``."""
    stack: list[int] = []
    for i in range(oi):
        name = str(ops[i].operator)
        if name in ("BDC", "BMC"):
            stack.append(i)
        elif name == "EMC" and stack:
            stack.pop()
    return stack[-1] if stack else None


def _has_mcid_kid(se, page_obj, m: int) -> bool:
    for k in _kids_raw(se):
        if isinstance(k, pikepdf.Dictionary):
            if k.get("/Type") == N.MCR and int(k.get("/MCID", -1)) == m and \
                    (k.get("/Pg") is None or k.Pg.objgen == page_obj.objgen):
                return True
        else:
            try:
                if int(k) == m:
                    return True
            except Exception:
                pass
    return False


def _replace_mcid_kid(se, page_obj, m: int, items: list) -> bool:
    kids = _kids_raw(se)
    for i, k in enumerate(kids):
        is_int = not isinstance(k, pikepdf.Dictionary)
        if is_int:
            try:
                hit = int(k) == m
            except Exception:
                hit = False
        else:
            hit = k.get("/Type") == N.MCR and int(k.get("/MCID", -1)) == m and \
                (k.get("/Pg") is None or k.Pg.objgen == page_obj.objgen)
        if hit:
            new = []
            for it in items:
                if isinstance(it, int) and not is_int:
                    new.append(pikepdf.Dictionary(Type=N.MCR, MCID=it, Pg=page_obj))
                else:
                    new.append(it)
            _set_kids(se, kids[:i] + new + kids[i + 1:])
            return True
    return False


def _apply_segments(pages: _Pages, pi: int, owner, segs: list[tuple[int, bool]], special_se) -> bool:
    """Structure side of _isolate: new MCIDs of the owner and the special element; ParentTree entries."""
    arr = pages.array(pi)
    page_obj = pages.pdf.pages[pi].obj
    if arr is None:
        return False
    orig = next(mc for mc, sp in segs if not sp) if any(not sp for _, sp in segs) else None
    for mc, sp in segs:
        while len(arr) <= mc:
            arr.append(None)
        arr[mc] = special_se if sp else owner
    items: list = []
    for mc, sp in segs:
        if sp:
            if special_se is not None and items is not None:
                items.append(special_se)
        else:
            items.append(mc)
    if orig is None:
        return False
    return _replace_mcid_kid(owner, page_obj, orig, items)


# ---------------------------------------------------------------------------


def _ordered_spans(ir: DocumentIR, el, spans: dict) -> list[TextSpan]:
    out = [spans[c.ref_id] for c in el.content if c.kind == "span" and c.ref_id in spans]
    return out


def apply(pdf: pikepdf.Pdf, ir: DocumentIR, report: dict, el_by_objgen: dict, source_pdf=None) -> None:
    changes: dict[str, int] = defaultdict(int)
    stroot = pdf.Root.get("/StructTreeRoot")
    if stroot is None:
        return
    spans = ir.span_index()
    se_of: dict[str, Any] = {}
    for og, el in el_by_objgen.items():
        try:
            se_of[el.id] = pdf.get_object(og)
        except Exception:
            pass
    notes = [el for el in ir.elements.values() if el.role == Role.NOTE and el.id in se_of]
    if not notes:
        return
    src = pikepdf.open(source_pdf) if source_pdf is not None else None
    pages = _Pages(pdf, stroot, src)
    note_span_ids: set[str] = set()

    def collect(el, depth=0):
        for c in el.content:
            if c.kind == "span":
                note_span_ids.add(c.ref_id)
        for k in el.children:
            if k in ir.elements and depth < 8:
                collect(ir.elements[k], depth + 1)

    for n in notes:
        collect(n)
    body_size = statistics.median([s.font_size for p in ir.pages for s in p.spans if s.text.strip()] or [10.0])
    de = (ir.metadata.lang or "").lower().startswith("de")
    for note in notes:
        note_se = se_of[note.id]
        blocks = [ir.elements[c] for c in note.children if c in ir.elements] or [note]
        labelled = []
        for blk in blocks:
            leaves = _leaves(ir, blk, spans)
            if not leaves:
                continue
            first_el, first_spans = leaves[0]
            nxt = first_spans[1] if len(first_spans) > 1 else (leaves[1][1][0] if len(leaves) > 1 else None)
            lab = first_spans[0]
            if nxt is None or not NUM_RE.fullmatch(lab.text.strip()) or lab.font_size >= 0.9 * nxt.font_size:
                continue
            blk_se = se_of.get(blk.id) if blk is not note else note_se
            owner_se = se_of.get(first_el.id) if first_el is not note else note_se
            if blk_se is None or owner_se is None:
                continue
            labelled.append((blk_se, owner_se, len(first_spans) == 1, lab, int(lab.text.strip())))
        if not labelled:
            changes["notes_without_number"] += 1
            continue
        targets = _split_note(pdf, note_se, [b for b, _, _, _, _ in labelled], changes)
        for (blk_se, owner_se, whole, lab, num), tgt in zip(labelled, targets):
            if whole and owner_se.objgen != blk_se.objgen:
                _retag_label(tgt, owner_se, changes)  # the number is a Span of its own: it becomes the Lbl
            else:
                _label(pages, ir, tgt, owner_se, lab, changes)
            mark = _find_mark(ir, lab, num, note_span_ids, body_size)
            if mark is None:
                changes["footnote_marks_not_found"] += 1
                continue
            _link(pdf, pages, ir, mark, tgt, num, de, changes)
    pages.write()
    if src is not None:
        src.close()
    stroot.ParentTreeNextKey = max([int(k) for k in pages.pt] + [int(stroot.get("/ParentTreeNextKey", 0)) - 1]) + 1
    done = {k: v for k, v in changes.items() if v}
    report["footnotes"] = done
    if done:
        ir.add_decision(stage="write", rule="writer.footnotes", outcome="applied",
                        reason="footnote numbers tagged Lbl; reference marks linked to their Note (Link + Ref)",
                        features=done)


def _leaves(ir: DocumentIR, el, spans: dict, depth: int = 0) -> list:
    """(element, its spans) for the elements that carry text, in document order."""
    out = []
    own = _ordered_spans(ir, el, spans)
    if own:
        out.append((el, own))
    for c in el.children:
        if c in ir.elements and depth < 8:
            out.extend(_leaves(ir, ir.elements[c], spans, depth + 1))
    return out


def _retag_label(note_se, span_se, changes) -> None:
    par = span_se.get("/P")
    if _is_se(par):
        _set_kids(par, [k for k in _kids_raw(par) if not (_is_se(k) and k.objgen == span_se.objgen)])
    span_se.S = N.Lbl
    span_se.P = note_se
    _set_kids(note_se, [span_se] + _kids_raw(note_se))
    changes["footnote_labels_tagged"] += 1


def _split_note(pdf, note_se, blk_ses: list, changes) -> list:
    """One Note per footnote: further numbered blocks of a Note move into new Note siblings."""
    if len(blk_ses) <= 1 or not all(b.is_indirect and b.get("/P") is not None and b.P.objgen == note_se.objgen
                                    for b in blk_ses):
        return [note_se] * len(blk_ses)
    par = note_se.get("/P")
    kids = _kids_raw(note_se)
    idx = [next((i for i, k in enumerate(kids) if _is_se(k) and k.objgen == b.objgen), None) for b in blk_ses]
    if None in idx or idx != sorted(idx) or idx[0] != 0 or not _is_se(par):
        return [note_se] * len(blk_ses)
    groups = [kids[idx[j]:(idx[j + 1] if j + 1 < len(idx) else len(kids))] for j in range(len(idx))]
    out = [note_se]
    base_id = note_se.get("/ID")
    _set_kids(note_se, groups[0])
    new_notes = []
    for j, g in enumerate(groups[1:], start=2):
        n = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=note_se.S, P=par))
        if "/Pg" in note_se:
            n.Pg = note_se.Pg
        if base_id is not None:
            n.ID = pikepdf.String(f"{bytes(base_id).decode('latin-1', 'replace')}-{j}")
            root = pdf.Root.StructTreeRoot
            if root.get("/IDTree") is not None:
                try:
                    pikepdf.NameTree(root.IDTree)[str(n.ID)] = n
                except Exception:
                    pass
        for k in g:
            if _is_se(k):
                k.P = n
        _set_kids(n, g)
        new_notes.append(n)
        out.append(n)
    pk = _kids_raw(par)
    pos = next(i for i, k in enumerate(pk) if _is_se(k) and k.objgen == note_se.objgen)
    _set_kids(par, pk[:pos + 1] + new_notes + pk[pos + 1:])
    changes["notes_split"] += len(new_notes)
    return out


def _label(pages: _Pages, ir: DocumentIR, note_se, blk_se, lab: TextSpan, changes) -> None:
    if lab.existing_mcid is None or not _has_mcid_kid(blk_se, pages.pdf.pages[lab.page].obj, lab.existing_mcid):
        changes["footnote_labels_not_separable"] += 1
        return
    segs = _isolate(pages, ir, lab, "Lbl")
    if segs is None or not segs[0][1]:
        if segs is not None:
            changes["footnote_labels_not_first"] += 1  # (content already re-segmented; Lbl stays in the block)
        else:
            changes["footnote_labels_not_separable"] += 1
        if segs is None:
            return
    pi = lab.page
    page_obj = pages.pdf.pages[pi].obj
    lbl = pages.pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.Lbl, P=note_se, Pg=page_obj))
    special = [mc for mc, sp in segs if sp]
    lbl.K = special[0] if len(special) == 1 else pikepdf.Array(special)
    if segs[0][1]:
        # Lbl is the first child of the Note; the block keeps the rest of the text
        if not _apply_segments(pages, pi, blk_se, segs, None):
            _discard(pages, pi)
            return
        _commit(pages, pi)
        arr = pages.array(pi)
        for mc in special:
            arr[mc] = lbl
        kids = _kids_raw(note_se)
        _set_kids(note_se, [lbl] + kids)
    else:
        lbl.P = blk_se
        if not _apply_segments(pages, pi, blk_se, segs, lbl):
            _discard(pages, pi)
            return
        _commit(pages, pi)
    changes["footnote_labels_tagged"] += 1


def _find_mark(ir: DocumentIR, lab: TextSpan, num: int, note_span_ids: set, body_size: float) -> Optional[TextSpan]:
    """The superscript reference mark with the same number: same page (else the previous one), above the note,
    smaller than the body text, unique."""
    for pi in (lab.page, lab.page - 1):
        if pi < 0:
            continue
        cands = [s for s in ir.pages[pi].spans
                 if s.id not in note_span_ids and s.text.strip() == str(num) and s.font_size < 0.9 * body_size
                 and s.existing_mcid is not None and (pi != lab.page or s.bbox.y0 > lab.bbox.y1)]
        if len(cands) == 1:
            return cands[0]
        if len(cands) > 1:
            return None
    return None


def _link(pdf, pages: _Pages, ir: DocumentIR, mark: TextSpan, note_se, num: int, de: bool, changes) -> None:
    pi = mark.page
    arr = pages.array(pi)
    if arr is None or mark.existing_mcid is None or mark.existing_mcid >= len(arr):
        changes["footnote_marks_without_owner"] += 1
        return
    owner = arr[mark.existing_mcid]
    if not _is_se(owner):
        changes["footnote_marks_without_owner"] += 1
        return
    page_obj = pdf.pages[pi].obj
    if not _has_mcid_kid(owner, page_obj, mark.existing_mcid):
        changes["footnote_marks_without_owner"] += 1
        return
    link_se = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.Link, P=owner, Pg=page_obj))
    segs = _isolate(pages, ir, mark, "Link")
    if segs is None:
        changes["footnote_marks_not_separable"] += 1
        return
    if not _apply_segments(pages, pi, owner, segs, link_se):
        _discard(pages, pi)
        changes["footnote_marks_not_separable"] += 1
        return
    _commit(pages, pi)
    special = [mc for mc, sp in segs if sp]
    # target position: top of the note
    tpg = note_se.get("/Pg")
    tpage = tpg if isinstance(tpg, pikepdf.Dictionary) else page_obj
    b = mark.bbox
    dest = pikepdf.Array([tpage, N.XYZ, None, None, None])
    annot = pdf.make_indirect(pikepdf.Dictionary(
        Type=N.Annot, Subtype=N.Link, Rect=pikepdf.Array([round(b.x0, 2), round(b.y0, 2), round(b.x1, 2), round(b.y1, 2)]),
        Border=pikepdf.Array([0, 0, 0]), F=4, P=page_obj,
        Contents=pikepdf.String(f"Fußnote {num}" if de else f"Footnote {num}"),
        A=pikepdf.Dictionary(S=N.GoTo, D=dest, SD=pikepdf.Array([note_se, N.XYZ, None, None, None]))))
    if page_obj.get("/Annots") is None:
        page_obj.Annots = pdf.make_indirect(pikepdf.Array())
    page_obj.Annots.append(annot)
    page_obj.Tabs = N.S
    key = max(list(pages.pt) + [-1]) + 1
    annot.StructParent = key
    pages.pt[key] = link_se
    _add_parent_tree_entry(pdf.Root.StructTreeRoot, key, link_se)
    link_se.K = pikepdf.Array(special + [pikepdf.Dictionary(Type=N.OBJR, Obj=annot, Pg=page_obj)])
    link_se.Ref = pikepdf.Array([note_se])
    refs = note_se.get("/Ref")
    note_se.Ref = pikepdf.Array((list(refs) if isinstance(refs, pikepdf.Array) else []) + [link_se])
    changes["footnote_marks_linked"] += 1


def _add_parent_tree_entry(stroot, key: int, value) -> None:
    pt = stroot.get("/ParentTree")
    node = pt
    while isinstance(node, pikepdf.Dictionary) and "/Nums" not in node and node.get("/Kids"):
        node = node.Kids[-1]  # keys are ascending: the new (largest) key goes into the last leaf
    if not isinstance(node, pikepdf.Dictionary):
        return
    if "/Nums" not in node:
        node.Nums = pikepdf.Array()
    node.Nums.append(key)
    node.Nums.append(value)
    lim = node.get("/Limits")
    if isinstance(lim, pikepdf.Array) and len(lim) == 2:
        node.Limits = pikepdf.Array([lim[0], key])
    if pt is not node and isinstance(pt.get("/Limits"), pikepdf.Array):
        pt.Limits = pikepdf.Array([pt.Limits[0], key])
