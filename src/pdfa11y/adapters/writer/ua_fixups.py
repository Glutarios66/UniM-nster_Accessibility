"""Document-level PDF/UA-1 repairs on the *written* PDF (rebuild and preserve mode).

Each repair is deterministic, targets one veraPDF/Matterhorn failure condition, changes nothing that
is visible (or only replaces a font substitute by the same font program) and is recorded as a
decision in the IR and as a counter in ``write_mapping.json``:

==========================  =====================  ==========================================
repair                      PDF/UA-1 rule          what is changed
==========================  =====================  ==========================================
list items                  7.2-20                 LI children other than Lbl/LBody are moved into an LBody
note IDs                    7.9-1                  Note without /ID gets a unique ID, registered in the IDTree (D55)
table rows                  7.2-42/43              short rows: ColSpan or empty cells (geometry of the cells)
table header scope          7.5-1                  TH without Scope: Column (header row) / Row (row header)
heading levels              7.4.2-1                skipped levels are closed up (H2 > H4  ->  H2 > H3)
annotation descriptions     7.18.1-2, 7.18.5-2     /Contents from the covered text, URI or target page
optional content names      7.10-1/-2              /Name for OC configurations, /AS removed
CharSet (Type 1)            7.21.4.2-1             optional /CharSet removed (not for PDF/A-1)
.notdef references          7.21.8-1               CID 0 removed from strings, advance kept by a TJ offset
missing font programs       7.21.4.1-1             embedded: same-family subset in the file or the
                                                   installed font with the same PostScript name
missing ToUnicode           7.21.7-1               see tounicode.py (font cmap / glyph names / OCR-verified)
incomplete ToUnicode        7.21.7-1               missing codes of simple fonts from their glyph names (tounicode.py)
symbol-font PUA values      UA-2 8.4.3 (PER-19)    ToUnicode PUA values of Wingdings/Symbol -> real Unicode
caption placement           UA-2 8.2.5.27 (PER-04) Caption + its Figure in a Sect / into its Table or L;
                                                   captions without a neighbouring target -> P
document root               UA-2 8.2.5.2 (PER-06)  root kids moved into the single Document (or wrapped)
orphan MCIDs in forms       7.1 / PER-03, PER-06   MCIDs no MCR points to are removed (stale /StructParents)
embedded-file names         7.11-1                 /UF from /F (or /F from /UF) of file specifications with /EF
painting without a path     ISO 32000-2 8.2 (Fig. 9) f/B/S... with no current path paint nothing: removed, and a
                                                   marked-content sequence without MCID that becomes empty
==========================  =====================  ==========================================
"""

from __future__ import annotations

import hashlib
import io
import os
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator, Optional

import pikepdf

from pdfa11y.ir.models import DocumentIR, Element, Role, Severity
from pdfa11y.pdfutil import pdf_text

N = pikepdf.Name


# ---------------------------------------------------------------------------
# structure tree helpers
# ---------------------------------------------------------------------------


def _is_se(x: Any) -> bool:
    return isinstance(x, pikepdf.Dictionary) and "/S" in x and x.get("/Type") not in (N.MCR, N.OBJR)


def _kids_raw(se) -> list:
    k = se.get("/K")
    if k is None:
        return []
    return list(k) if isinstance(k, pikepdf.Array) else [k]


def _set_kids(se, kids: list) -> None:
    if not kids:
        if "/K" in se:
            del se["/K"]
    elif len(kids) == 1:
        se.K = kids[0]
    else:
        se.K = pikepdf.Array(kids)


class _Roles:
    def __init__(self, stroot):
        rm = stroot.get("/RoleMap")
        self.map = {str(k): str(v) for k, v in rm.items()} if isinstance(rm, pikepdf.Dictionary) else {}

    def std(self, se) -> str:
        s = str(se.get("/S", ""))
        seen = set()
        while s in self.map and s not in seen:
            seen.add(s)
            s = self.map[s]
        return s.lstrip("/")


def _walk(stroot) -> Iterator[Any]:
    """Structure elements in document (pre-)order."""
    stack = list(reversed(_kids_raw(stroot)))
    seen: set = set()
    while stack:
        se = stack.pop()
        if not _is_se(se):
            continue
        if se.is_indirect:
            if se.objgen in seen:
                continue
            seen.add(se.objgen)
        yield se
        stack.extend(reversed(_kids_raw(se)))


def _table_attr(se, key: str) -> Any:
    a = se.get("/A")
    for d in (list(a) if isinstance(a, pikepdf.Array) else [a] if a is not None else []):
        if isinstance(d, pikepdf.Dictionary) and key in d:
            return d[key]
    return None


def _set_table_attr(se, key: str, value: Any) -> None:
    a = se.get("/A")
    dicts = list(a) if isinstance(a, pikepdf.Array) else [a] if a is not None else []
    for d in dicts:
        if isinstance(d, pikepdf.Dictionary) and d.get("/O") == N.Table:
            d[key] = value
            return
    new = pikepdf.Dictionary({"/O": N.Table, key: value})
    if a is None:
        se.A = new
    elif isinstance(a, pikepdf.Array):
        a.append(new)
    else:
        se.A = pikepdf.Array([a, new])


def _int(v: Any, default: int = 1) -> int:
    try:
        return max(1, int(v))
    except Exception:
        return default


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def apply(pdf: pikepdf.Pdf, ir: DocumentIR, report: dict, el_by_objgen: dict, pdfa_part: str = "",
          source_pdf: Optional[Path] = None) -> None:
    changes: dict[str, int] = defaultdict(int)
    stroot = pdf.Root.get("/StructTreeRoot")
    if stroot is not None:
        roles = _Roles(stroot)
        _fix_lists(pdf, stroot, roles, changes)
        _fix_tables(pdf, stroot, roles, el_by_objgen, changes)
        _fix_headings(stroot, roles, el_by_objgen, ir, changes)
        _fix_captions(pdf, stroot, roles, el_by_objgen, changes)
        _fix_heading_in_p(pdf, stroot, roles, changes)
        _fix_root(pdf, stroot, roles, changes)
        _fix_note_ids(pdf, stroot, roles, changes)
        _strip_orphan_form_mcids(pdf, stroot, changes)
    _fix_annotation_contents(pdf, ir, changes)
    _fix_oc_names(pdf, changes)
    _drop_charsets(pdf, ir, changes, pdfa_part)
    _fix_notdef(pdf, changes)
    _fix_empty_paint(pdf, ir, changes)
    _fix_filespecs(pdf, ir, changes)
    _embed_missing_fonts(pdf, ir, changes)
    from pdfa11y.adapters.writer import tounicode
    tounicode.repair(pdf, ir, source_pdf, changes)
    tounicode.repair_simple(pdf, ir, changes)
    tounicode.repair_incomplete(pdf, ir, changes)
    tounicode.repair_pua(pdf, ir, changes)
    done ={k: v for k, v in changes.items() if v}
    report["ua_fixups"] = done
    if done:
        ir.add_decision(stage="write", rule="writer.ua_fixups", outcome="applied",
                        reason="deterministic PDF/UA-1 repairs on the written file (see ua_fixups.py)",
                        features=done)


# ---------------------------------------------------------------------------
# 7.9-1: every Note has an ID (footnotes from the structure stage, D55)
# ---------------------------------------------------------------------------


def _fix_note_ids(pdf, stroot, roles: "_Roles", changes) -> None:
    notes = [se for se in _walk(stroot) if roles.std(se) == "Note" and "/ID" not in se]
    if not notes:
        return
    tree = pikepdf.NameTree(stroot.IDTree) if stroot.get("/IDTree") is not None else pikepdf.NameTree.new(pdf)
    if stroot.get("/IDTree") is None:
        stroot.IDTree = tree.obj
    used = set(tree.keys())
    n = 0
    for se in notes:
        while True:
            n += 1
            ident = f"note-{n}"
            if ident not in used:
                break
        se.ID = pikepdf.String(ident)
        tree[ident] = se
        used.add(ident)
        changes["note_ids_added"] += 1


# ---------------------------------------------------------------------------
# 7.2-20: LI may contain only Lbl and LBody
# ---------------------------------------------------------------------------


def _fix_lists(pdf, stroot, roles: _Roles, changes) -> None:
    for li in list(_walk(stroot)):
        if roles.std(li) != "LI":
            continue
        kids = _kids_raw(li)
        if all(not _is_se(k) or roles.std(k) in ("Lbl", "LBody") for k in kids):
            continue
        new: list = []
        body = None
        for k in kids:
            if _is_se(k) and roles.std(k) == "LBody":
                body = k
                new.append(k)
            elif _is_se(k) and roles.std(k) != "Lbl":
                if body is None:
                    body = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.LBody, P=li))
                    if "/Pg" in li:
                        body.Pg = li.Pg
                    new.append(body)
                    changes["list_lbody_created"] += 1
                _set_kids(body, _kids_raw(body) + [k])
                k.P = body
                changes["list_children_moved_into_lbody"] += 1
                if "/ActualText" in body:  # the LBody now holds structure (e.g. a nested list) the text would hide
                    del body["/ActualText"]
                    changes["actual_text_dropped_nested"] += 1
            else:
                new.append(k)
        _set_kids(li, new)


# ---------------------------------------------------------------------------
# 7.2-42/43 regular table grid, 7.5-1 TH scope
# ---------------------------------------------------------------------------


def _rows_of(table, roles: _Roles) -> list:
    rows = []
    for k in _kids_raw(table):
        if not _is_se(k):
            continue
        r = roles.std(k)
        if r == "TR":
            rows.append(k)
        elif r in ("THead", "TBody", "TFoot"):
            rows.extend(x for x in _kids_raw(k) if _is_se(x) and roles.std(x) == "TR")
    return rows


def _grid(rows, roles: _Roles):
    """Column placement like veraPDF: (start column, colspan) per cell, width per row."""
    occupied: dict[int, set[int]] = defaultdict(set)
    placed: list[list[tuple[Any, int, int, int]]] = []
    for ri, row in enumerate(rows):
        cells = [c for c in _kids_raw(row) if _is_se(c) and roles.std(c) in ("TH", "TD")]
        col = 0
        out = []
        for c in cells:
            while col in occupied[ri]:
                col += 1
            cs, rs = _int(_table_attr(c, "/ColSpan")), _int(_table_attr(c, "/RowSpan"))
            for r in range(ri, min(len(rows), ri + rs)):
                occupied[r].update(range(col, col + cs))
            out.append((c, col, cs, rs))
            col += cs
        placed.append(out)
    widths = [(max(occupied[ri]) + 1) if occupied[ri] else 0 for ri in range(len(rows))]
    return placed, widths, occupied


def _fix_tables(pdf, stroot, roles: _Roles, el_by_objgen: dict, changes) -> None:
    for table in list(_walk(stroot)):
        if roles.std(table) != "Table":
            continue
        rows = _rows_of(table, roles)
        if not rows:
            continue
        placed, widths, occupied = _grid(rows, roles)
        width = max(widths)
        if width and any(w != width for w in widths):
            ranges = _column_ranges(placed, widths, width, el_by_objgen)
            for ri, row in enumerate(rows):
                if widths[ri] == width:
                    continue
                if not (ranges and _fill_by_geometry(pdf, row, placed[ri], occupied[ri], ranges, el_by_objgen, roles, changes)):
                    _fill_by_span(pdf, row, placed[ri], occupied[ri], width, roles, changes)
            placed, widths, occupied = _grid(rows, roles)
        _fix_scope(table, rows, placed, roles, changes)


def _bbox(se, el_by_objgen: dict):
    el: Optional[Element] = el_by_objgen.get(se.objgen) if se.is_indirect else None
    return el.bbox if el is not None and el.bbox is not None else None


def _column_ranges(placed, widths, width, el_by_objgen) -> Optional[list[tuple[float, float]]]:
    """x-ranges of the columns, taken from a complete row whose cells all have one column and a box."""
    for ri, cells in enumerate(placed):
        if widths[ri] != width or len(cells) != width or any(cs != 1 for _, _, cs, _ in cells):
            continue
        boxes = [_bbox(c, el_by_objgen) for c, _, _, _ in cells]
        if all(b is not None for b in boxes):
            xs = [(b.x0, b.x1) for b in boxes]
            if all(xs[i][0] < xs[i + 1][0] for i in range(len(xs) - 1)):
                return xs
    return None


def _empty_cell(pdf, row, role: str):
    d = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N("/" + role), P=row))
    if "/Pg" in row:
        d.Pg = row.Pg
    return d


def _fill_by_geometry(pdf, row, cells, occ_row: set, ranges, el_by_objgen, roles, changes) -> bool:
    """Assign each cell to the columns its box overlaps; empty cells fill the gaps."""
    width = len(ranges)
    assign = []
    last_end = -1
    for c, start, cs, rs in cells:
        b = _bbox(c, el_by_objgen)
        if b is None:
            return False
        cols = [i for i, (x0, x1) in enumerate(ranges)
                if min(b.x1, x1) - max(b.x0, x0) > 0.5 * min(x1 - x0, b.x1 - b.x0)]
        if not cols:
            cols = [min(range(width), key=lambda i: abs((ranges[i][0] + ranges[i][1]) / 2 - (b.x0 + b.x1) / 2))]
        s, e = cols[0], cols[-1]
        if s <= last_end:
            return False
        assign.append((c, s, e, rs))
        last_end = e
    own = {c.objgen for c, *_ in cells if c.is_indirect}
    spanned = occ_row - {col for c, s, cs, rs in cells for col in range(s, s + cs)}  # covered by RowSpans above
    for c, s, e, _ in assign:
        if spanned & set(range(s, e + 1)):
            return False
    role = "TH" if cells and all(roles.std(c) == "TH" for c, *_ in cells) else "TD"
    new_kids: list = []
    col = 0
    queue = list(assign)
    for k in _kids_raw(row):
        if not (_is_se(k) and k.is_indirect and k.objgen in own):
            new_kids.append(k)
            continue
        c, s, e, _ = queue.pop(0)
        while col < s:
            if col not in spanned:
                new_kids.append(_empty_cell(pdf, row, role))
                changes["table_empty_cells_added"] += 1
            col += 1
        if e > s:
            _set_table_attr(c, "/ColSpan", e - s + 1)
            changes["table_colspans_set"] += 1
        new_kids.append(k)
        col = e + 1
    while col < width:
        if col not in spanned:
            new_kids.append(_empty_cell(pdf, row, role))
            changes["table_empty_cells_added"] += 1
        col += 1
    _set_kids(row, new_kids)
    return True


def _fill_by_span(pdf, row, cells, occ_row: set, width: int, roles, changes) -> None:
    missing = width - ((max(occ_row) + 1) if occ_row else 0)
    if missing <= 0:
        return
    if cells and cells[-1][3] == 1:
        c, _, cs, _ = cells[-1]
        _set_table_attr(c, "/ColSpan", cs + missing)
        changes["table_colspans_set"] += 1
        return
    kids = _kids_raw(row)
    for _ in range(missing):
        kids.append(_empty_cell(pdf, row, "TD"))
        changes["table_empty_cells_added"] += 1
    _set_kids(row, kids)


def _fix_scope(table, rows, placed, roles: _Roles, changes) -> None:
    if any(_table_attr(c, "/Headers") is not None for cells in placed for c, *_ in cells):
        return  # the author used explicit Headers/IDs - leave the association alone
    in_head = set()
    for k in _kids_raw(table):
        if _is_se(k) and roles.std(k) == "THead":
            in_head.update(x.objgen for x in _kids_raw(k) if _is_se(x) and x.is_indirect)
    for ri, cells in enumerate(placed):
        row = rows[ri]
        all_th = cells and all(roles.std(c) == "TH" for c, *_ in cells)
        for c, start, _, _ in cells:
            if roles.std(c) != "TH" or _table_attr(c, "/Scope") is not None:
                continue
            leading = all(roles.std(x) == "TH" for x, s, *_ in cells if s < start)
            if all_th or (row.is_indirect and row.objgen in in_head) or ri == 0:
                scope = N.Column
            elif leading:
                scope = N.Row
            else:
                scope = N.Column
            _set_table_attr(c, "/Scope", scope)
            changes["table_th_scope_set"] += 1


# ---------------------------------------------------------------------------
# 7.4.2-1 heading levels without gaps
# ---------------------------------------------------------------------------


def _fix_headings(stroot, roles: _Roles, el_by_objgen: dict, ir: DocumentIR, changes) -> None:
    stack: list[tuple[int, int]] = []  # (original level, new level)
    for se in _walk(stroot):
        r = roles.std(se)
        if not re.fullmatch(r"H[1-6]", r):
            continue
        lvl = int(r[1])
        while stack and stack[-1][0] >= lvl:
            stack.pop()
        new = stack[-1][1] + 1 if stack else 1
        new = min(new, lvl)  # never deepen, only close gaps
        stack.append((lvl, new))
        if new != lvl:
            se.S = N(f"/H{new}")
            changes["heading_levels_closed_up"] += 1
            el = el_by_objgen.get(se.objgen) if se.is_indirect else None
            if el is not None:
                el.role = Role.heading(new)
                el.heading_level = new


# ---------------------------------------------------------------------------
# PDF/UA-2 8.2.5.27 (PER-04): a Caption is the first or last child of the element it describes.
# Table and L take the Caption as a child. A Figure does not: its Alt replaces its content for assistive
# technology, so the caption text would be lost - Figure and Caption are grouped in a Sect instead.
# ---------------------------------------------------------------------------

CAPTION_TARGETS = {"Figure", "Table", "Formula", "L"}
CAPTION_PARENTS = {"Figure", "Table", "Formula", "L", "Part", "Sect"}  # ISO/TS 32005


def _fix_captions(pdf, stroot, roles: _Roles, el_by_objgen: dict, changes) -> None:
    by_id = {el.id: og for og, el in el_by_objgen.items()}
    parents = [se for se in [stroot, *_walk(stroot)]
               if any(_is_se(k) and roles.std(k) == "Caption" for k in _kids_raw(se))]
    for par in parents:
        _captions_in(pdf, par, roles, el_by_objgen, by_id, changes)


def _caption_partner(i: int, kids: list, role_of: list, el_by_objgen: dict, by_id: dict) -> Optional[int]:
    c = kids[i]
    el = el_by_objgen.get(c.objgen) if c.is_indirect else None
    if el is not None and el.caption_for in by_id:
        og = by_id[el.caption_for]
        for j, k in enumerate(kids):
            if role_of[j] in CAPTION_TARGETS and k.is_indirect and k.objgen == og:
                return j
    # nearest neighbour across further captions: the element before first (captions usually follow)
    for step in (-1, 1):
        j = i + step
        while 0 <= j < len(kids) and role_of[j] == "Caption":
            j += step
        if 0 <= j < len(kids) and role_of[j] in CAPTION_TARGETS:
            return j
    return None


def _one_caption(pdf, caps: list, el_by_objgen: dict, changes):
    """Several caption elements on one side of a target -> one Caption with the former captions as P."""
    if len(caps) <= 1:
        return caps[0] if caps else None
    cap = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.Caption))
    for c in caps:
        c.S = N.P
        c.P = cap
        el = el_by_objgen.get(c.objgen) if c.is_indirect else None
        if el is not None:
            el.role = Role.P
    _set_kids(cap, caps)
    if "/Pg" in caps[0]:
        cap.Pg = caps[0].Pg
    changes["captions_merged"] += len(caps) - 1
    return cap


def _captions_in(pdf, par, roles: _Roles, el_by_objgen: dict, by_id: dict, changes) -> None:
    kids = _kids_raw(par)
    n = len(kids)
    prole = roles.std(par)
    role_of = [roles.std(k) if _is_se(k) else "" for k in kids]
    bad = [i for i, r in enumerate(role_of) if r == "Caption" and not (prole in CAPTION_PARENTS and i in (0, n - 1))]
    if not bad:
        return
    groups: dict[int, list[int]] = defaultdict(list)
    for i in bad:
        j = _caption_partner(i, kids, role_of, el_by_objgen, by_id)
        if j is not None:
            groups[j].append(i)
            continue
        # a "caption" with no figure/table next to it describes nothing: keep the text as a paragraph
        kids[i].S = N.P
        el = el_by_objgen.get(kids[i].objgen) if kids[i].is_indirect else None
        if el is not None:
            el.role = Role.P
            el.caption_for = None
        changes["captions_without_target_retagged_p"] += 1
    if not groups:
        return
    moved = {i for cs in groups.values() for i in cs}
    out = []
    for i, k in enumerate(kids):
        if i in moved:
            continue
        if i not in groups:
            out.append(k)
            continue
        before = _one_caption(pdf, [kids[c] for c in groups[i] if c < i], el_by_objgen, changes)
        after = _one_caption(pdf, [kids[c] for c in groups[i] if c > i], el_by_objgen, changes)
        # PDF/UA-1 7.2-40: in L the Caption may only be the first child -> a caption after a list goes the Sect way
        if role_of[i] == "Table" or (role_of[i] == "L" and after is None):
            inner = ([before] if before is not None else []) + _kids_raw(k) + ([after] if after is not None else [])
            for c in (before, after):
                if c is not None:
                    c.P = k
            _set_kids(k, inner)
            out.append(k)
            changes[f"captions_moved_into_{role_of[i].lower()}"] += 1
            continue
        wrap = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.Sect, P=par))
        seq = ([before] if before is not None else []) + [k] + ([after] if after is not None else [])
        for x in seq:
            x.P = wrap
        _set_kids(wrap, seq)
        if "/Pg" in k:
            wrap.Pg = k.Pg
        out.append(wrap)
        changes["figure_caption_grouped_in_sect"] += 1
    _set_kids(par, out)


# ---------------------------------------------------------------------------
# ISO/TS 32005 Table 5 P-Hn (PER-08): Word wraps headings in P. A P whose kids are only headings (and
# whitespace-free: no own content) is replaced by those headings; otherwise the P becomes a Div.
# ---------------------------------------------------------------------------


def _fix_heading_in_p(pdf, stroot, roles: _Roles, changes) -> None:
    for par in [stroot, *_walk(stroot)]:
        kids = _kids_raw(par)
        out, hit = [], False
        for k in kids:
            if not (_is_se(k) and roles.std(k) == "P"):
                out.append(k)
                continue
            inner = _kids_raw(k)
            is_head = [_is_se(x) and re.fullmatch(r"H[1-6]?", roles.std(x)) is not None for x in inner]
            if not any(is_head):
                out.append(k)
                continue
            hit = True
            # headings move up into the parent; each run of other kids stays a P (the first run keeps the
            # original P object, so ParentTree entries of its MCIDs stay valid; later runs get new P elements
            # and their MCIDs are re-pointed)
            first = True
            run: list = []

            def flush():
                nonlocal first
                if not run:
                    return
                if first:
                    target = k
                    first = False
                else:
                    target = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.P, P=par))
                    if "/Pg" in k:
                        target.Pg = k.Pg
                    _repoint_mcids(pdf, stroot, k, target, run)
                for x in run:
                    if _is_se(x):
                        x.P = target
                _set_kids(target, list(run))
                out.append(target)
                run.clear()

            for x, h in zip(inner, is_head):
                if h:
                    flush()
                    x.P = par
                    out.append(x)
                else:
                    run.append(x)
            flush()
            changes["headings_moved_out_of_p"] += sum(is_head)
        if hit:
            _set_kids(par, out)


def _repoint_mcids(pdf, stroot, old, new, kids) -> None:
    """ParentTree entries of the MCIDs in ``kids`` (direct content of ``old``) now point to ``new``."""
    pg = old.get("/Pg")
    mcids = []
    for x in kids:
        if isinstance(x, int) or (isinstance(x, pikepdf.Object) and not isinstance(x, pikepdf.Dictionary)):
            try:
                mcids.append((pg, int(x)))
            except Exception:
                pass
        elif isinstance(x, pikepdf.Dictionary) and x.get("/Type") == N.MCR:
            mcids.append((x.get("/Pg") or pg, _mcid(x.get("/MCID"))))
    if not mcids:
        return
    nums = _parent_tree_nums(stroot)
    by_key = {int(nums[i]): nums[i + 1] for i in range(0, len(nums) - 1, 2)}
    for page, m in mcids:
        sp = page.get("/StructParents") if isinstance(page, pikepdf.Dictionary) else None
        arr = by_key.get(int(sp)) if sp is not None else None
        if isinstance(arr, pikepdf.Array) and 0 <= m < len(arr):
            arr[m] = new


def _parent_tree_nums(stroot) -> list:
    """Flattened /Nums of the ParentTree (with /Kids levels)."""
    out: list = []
    stack = [stroot.get("/ParentTree")]
    while stack:
        n = stack.pop()
        if not isinstance(n, pikepdf.Dictionary):
            continue
        if "/Nums" in n:
            out.extend(list(n.Nums))
        stack.extend(reversed(list(n.get("/Kids") or [])))
    return out


# ---------------------------------------------------------------------------
# PDF/UA-2 8.2.5.2 / ISO 32005 (PER-06): the structure tree root has exactly one child, Document
# ---------------------------------------------------------------------------


def _fix_root(pdf, stroot, roles: _Roles, changes) -> None:
    kids = _kids_raw(stroot)
    if not kids or not all(_is_se(k) and k.is_indirect for k in kids):
        return
    docs = [i for i, k in enumerate(kids) if roles.std(k) == "Document"]
    if len(kids) == 1 and docs:
        return
    if len(docs) == 1:
        p = docs[0]
        doc = kids[p]
        others = kids[:p] + kids[p + 1:]
        for k in others:
            k.P = doc
        _set_kids(doc, kids[:p] + _kids_raw(doc) + kids[p + 1:])
        changes["root_children_moved_into_document"] += len(others)
    elif not docs:
        doc = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.Document, P=stroot))
        for k in kids:
            k.P = doc
        _set_kids(doc, kids)
        changes["document_root_added"] += 1
    else:
        return  # several Document elements: no safe automatic merge
    stroot.K = doc


# ---------------------------------------------------------------------------
# 7.1 / PER-03, PER-06: MCIDs in form XObjects that no MCR (with /Stm) refers to
# (left over from a discarded source structure tree; nested inside the page's own tagged content)
# ---------------------------------------------------------------------------


def _mcid(v: Any) -> int:
    try:
        return int(v)
    except Exception:
        return -1


def _strip_orphan_form_mcids(pdf, stroot, changes) -> None:
    refs: set = set()
    for se in _walk(stroot):
        for k in _kids_raw(se):
            if isinstance(k, pikepdf.Dictionary) and k.get("/Type") == N.MCR and isinstance(k.get("/Stm"), pikepdf.Stream):
                refs.add((k.Stm.objgen, _mcid(k.get("/MCID"))))
    I, Op = pikepdf.ContentStreamInstruction, pikepdf.Operator
    for owner, res, is_page in list(_streams(pdf)):
        if is_page or not owner.is_indirect:
            continue
        try:
            ops = _parse(owner, False)
        except Exception:
            continue
        props_res = res.get("/Properties") if isinstance(res, pikepdf.Dictionary) else None
        removed = kept = 0
        out = []
        for ins in ops:
            if str(ins.operator) == "BDC" and len(ins.operands) == 2:
                tag, props = ins.operands
                if isinstance(props, pikepdf.Name) and isinstance(props_res, pikepdf.Dictionary):
                    props = props_res.get(props)
                if isinstance(props, pikepdf.Dictionary) and "/MCID" in props:
                    if (owner.objgen, _mcid(props.MCID)) in refs:
                        kept += 1
                    else:
                        rest = {k: v for k, v in props.items() if k != "/MCID"}
                        t = tag if tag == N.Artifact else N.Span  # no structure role without a structure element
                        ins = I([t, pikepdf.Dictionary(rest)], Op("BDC")) if rest else I([t], Op("BMC"))
                        removed += 1
            out.append(ins)
        if removed:
            _write(pdf, owner, False, out)
            changes["orphan_form_mcids_removed"] += removed
        if not kept and "/StructParents" in owner:
            del owner["/StructParents"]
            changes["stale_form_structparents_removed"] += 1


# ---------------------------------------------------------------------------
# 7.18.1-2 / 7.18.5-2 annotation descriptions
# ---------------------------------------------------------------------------


def _fix_annotation_contents(pdf, ir: DocumentIR, changes) -> None:
    de = (ir.metadata.lang or "").lower().startswith("de")
    page_idx = {p.objgen: i for i, p in enumerate(pdf.pages)}
    for ir_page in ir.pages:
        annots = pdf.pages[ir_page.index].obj.get("/Annots") or []
        by_index = {a.annot_index: a for a in ir_page.annotations}
        for ai, a in enumerate(annots):
            if not isinstance(a, pikepdf.Dictionary):
                continue
            sub = a.get("/Subtype")
            if sub in (N.Widget, N.Popup) or (int(a.get("/F", 0)) & 2):
                continue
            if pdf_text(a.get("/Contents")).strip():
                continue
            a_ir = by_index.get(ai)
            text = ""
            if a_ir is not None:
                inside = [s for s in ir_page.spans if a_ir.rect.contains_point(s.bbox.cx, s.bbox.cy, tol=1.0)]
                text = " ".join(s.text for s in inside if not s.text.startswith("(cid:")).strip()
            if not text and sub == N.Link:
                act = a.get("/A")
                uri = pdf_text(act.get("/URI")) if isinstance(act, pikepdf.Dictionary) else ""
                if uri:
                    text = uri
                else:
                    dest = a.get("/Dest") or (act.get("/D") if isinstance(act, pikepdf.Dictionary) else None)
                    tgt = page_idx.get(dest[0].objgen) if isinstance(dest, pikepdf.Array) and len(dest) and \
                        dest[0].is_indirect else None
                    if tgt is not None:
                        text = f"Verweis auf Seite {tgt + 1}" if de else f"Link to page {tgt + 1}"
                    else:
                        text = "Verweis" if de else "Link"
            if not text:
                text = str(sub).lstrip("/")
            a.Contents = pikepdf.String(text[:500])
            changes["annotation_contents_set"] += 1


# ---------------------------------------------------------------------------
# 7.10-1/-2 optional content configuration names
# ---------------------------------------------------------------------------


def _fix_oc_names(pdf, changes) -> None:
    ocp = pdf.Root.get("/OCProperties")
    if not isinstance(ocp, pikepdf.Dictionary):
        return
    configs = []
    if isinstance(ocp.get("/D"), pikepdf.Dictionary):
        configs.append(("Standard", ocp.D))
    for i, c in enumerate(ocp.get("/Configs") or []):
        if isinstance(c, pikepdf.Dictionary):
            configs.append((f"Konfiguration {i + 1}", c))
    for name, c in configs:
        if not pdf_text(c.get("/Name")).strip():
            c.Name = pikepdf.String(name)
            changes["oc_config_names_set"] += 1
        if "/AS" in c:
            del c["/AS"]
            changes["oc_config_as_removed"] += 1


# ---------------------------------------------------------------------------
# 7.21.4.2-1 CharSet of Type 1 fonts
# ---------------------------------------------------------------------------


def _drop_charsets(pdf, ir: DocumentIR, changes, pdfa_part: str) -> None:
    ds = [o for o in pdf.objects if isinstance(o, pikepdf.Dictionary) and o.get("/Type") == N.FontDescriptor
          and "/CharSet" in o]
    if not ds:
        return
    if pdfa_part == "1":
        ir.add_issue("write.charset_kept_pdfa1", f"CharSet kept in {len(ds)} font(s): PDF/A-1 requires it",
                     Severity.WARNING, stage="write", requirement_ids=["ROB-05"])
        return
    for o in ds:
        del o["/CharSet"]
    changes["charsets_removed"] += len(ds)


# ---------------------------------------------------------------------------
# content stream walking (pages and form XObjects, resources inherited)
# ---------------------------------------------------------------------------


def _streams(pdf) -> Iterator[tuple[Any, Any, bool]]:
    """(stream owner, resources, is_page) for every page and every form XObject reachable from it."""
    seen: set = set()
    stack = []
    for p in pdf.pages:
        stack.append((p.obj, p.obj.get("/Resources") or pikepdf.Dictionary(), True))
    while stack:
        owner, res, is_page = stack.pop()
        key = owner.objgen if owner.is_indirect else id(owner)
        if key in seen:
            continue
        seen.add(key)
        yield owner, res, is_page
        for x in (res.get("/XObject") or {}).values():
            if isinstance(x, pikepdf.Stream) and x.get("/Subtype") == N.Form:
                stack.append((x, x.get("/Resources") or res, False))
        for a in (owner.get("/Annots") or []) if is_page else []:
            ap = a.get("/AP") if isinstance(a, pikepdf.Dictionary) else None
            for v in (ap.values() if isinstance(ap, pikepdf.Dictionary) else []):
                for s in ([v] if isinstance(v, pikepdf.Stream) else v.values() if isinstance(v, pikepdf.Dictionary) else []):
                    if isinstance(s, pikepdf.Stream):
                        stack.append((s, s.get("/Resources") or pikepdf.Dictionary(), False))


def _parse(owner, is_page) -> list:
    return list(pikepdf.parse_content_stream(pikepdf.Page(owner) if is_page else owner))


def _write(pdf, owner, is_page, ops) -> None:
    data = pikepdf.unparse_content_stream(ops)
    if is_page:
        owner.Contents = pdf.make_stream(data)
    else:
        owner.write(data)


def _strings(operands, op: str) -> list[bytes]:
    if op == "TJ":
        return [bytes(x) for x in operands[0] if isinstance(x, pikepdf.String)] if operands else []
    if op in ("Tj", "'", '"'):
        return [bytes(operands[-1])] if operands else []
    return []


# ---------------------------------------------------------------------------
# 7.21.8-1 references to .notdef (CID 0 of Identity-encoded CID fonts)
# ---------------------------------------------------------------------------


def _cid0_width(font) -> float:
    d = font.DescendantFonts[0]
    w = d.get("/W")
    if isinstance(w, pikepdf.Array):
        i = 0
        while i < len(w) - 1:
            first = int(w[i])
            nxt = w[i + 1]
            if isinstance(nxt, pikepdf.Array):
                if first == 0 and len(nxt):
                    return float(nxt[0])
                i += 2
            else:
                if first <= 0 <= int(nxt) and i + 2 < len(w):
                    return float(w[i + 2])
                i += 3
    return float(d.get("/DW", 1000))


def _identity_cid_font(font) -> bool:
    return (isinstance(font, pikepdf.Dictionary) and font.get("/Subtype") == N.Type0
            and font.get("/Encoding") in (N("/Identity-H"), N("/Identity-V")) and "/DescendantFonts" in font)


def _has_cid0(items) -> bool:
    for x in items:
        if isinstance(x, pikepdf.String):
            b = bytes(x)
            if any(b[i:i + 2] == b"\x00\x00" for i in range(0, len(b) - 1, 2)):
                return True
    return False


def _fix_notdef(pdf, changes) -> None:
    """Drop CID 0 (.notdef by definition, ISO 32000-1 9.7.4) from strings shown with Identity-H/V CID fonts.

    The glyph's advance is replaced by an equal TJ displacement, so every following glyph keeps its position.
    """
    for owner, res, is_page in list(_streams(pdf)):
        fonts = res.get("/Font") or {}
        cid_fonts = {str(k): f for k, f in fonts.items() if _identity_cid_font(f)}
        if not cid_fonts:
            continue
        try:
            ops = _parse(owner, is_page)
        except Exception:
            continue
        if not any(str(ins.operator) in ("Tj", "TJ", "'", '"') and
                   _has_cid0(list(ins.operands[0]) if str(ins.operator) == "TJ" else ins.operands[-1:])
                   for ins in ops if ins.operands):
            continue
        out = []
        font = None
        size = 1.0
        tc = 0.0
        gstack: list[tuple] = []
        n = 0
        I, Op = pikepdf.ContentStreamInstruction, pikepdf.Operator
        for ins in ops:
            o, name = ins.operands, str(ins.operator)
            if name == "q":
                gstack.append((font, size, tc))
            elif name == "Q" and gstack:
                font, size, tc = gstack.pop()
            elif name == "Tf" and len(o) == 2:
                font, size = cid_fonts.get(str(o[0])), (float(o[1]) or 1.0)
            elif name == "Tc" and o:
                tc = float(o[0])
            elif name == '"' and len(o) == 3:
                tc = float(o[1])
            if font is not None and name in ("Tj", "TJ", "'", '"') and o:
                items = list(o[0]) if name == "TJ" else [o[-1]]
                if _has_cid0(items):
                    adj = Decimal(str(round(-(_cid0_width(font) + tc * 1000.0 / size), 3)))
                    arr = pikepdf.Array()
                    for x in items:
                        if not isinstance(x, pikepdf.String):
                            arr.append(x)
                            continue
                        b = bytes(x)
                        buf = b""
                        for i in range(0, len(b) - 1, 2):
                            u = b[i:i + 2]
                            if u == b"\x00\x00":
                                if buf:
                                    arr.append(pikepdf.String(buf))
                                    buf = b""
                                arr.append(adj)
                                n += 1
                            else:
                                buf += u
                        if buf:
                            arr.append(pikepdf.String(buf))
                    if name == "'":
                        out.append(I([], Op("T*")))
                    elif name == '"':
                        out += [I([o[0]], Op("Tw")), I([o[1]], Op("Tc")), I([], Op("T*"))]
                    out.append(I([arr], Op("TJ")))
                    continue
            out.append(ins)
        if n:
            _write(pdf, owner, is_page, out)
            changes["notdef_glyphs_removed"] += n


# ---------------------------------------------------------------------------
# ISO 32000-2 8.2 / Figure 9: a path-painting operator is only allowed in a path object. PAC reports 'operator "f"
# not allowed in this current state'. WeasyPrint 68 writes "J j M f" / "... B" without any path (Test PDFs/test5.pdf,
# 393 operators). Painting an empty path paints nothing, so removing the operator does not change the page.
# ---------------------------------------------------------------------------

def _filespecs(pdf) -> list:
    """File specification dictionaries with an embedded file (/EF), direct or indirect, reachable from the catalog
    (EmbeddedFiles name tree, FileAttachment annotations, /AF arrays, structure elements)."""
    out, seen = [], set()
    stack = [pdf.Root]
    while stack:
        o = stack.pop()
        if isinstance(o, (pikepdf.Dictionary, pikepdf.Stream)):
            key = o.objgen if o.is_indirect else None
            if key is not None:
                if key in seen:
                    continue
                seen.add(key)
            if isinstance(o, pikepdf.Dictionary) and "/EF" in o and isinstance(o.get("/EF"), pikepdf.Dictionary):
                out.append(o)
            if isinstance(o, pikepdf.Stream):
                continue
            for k, v in o.items():
                if k in ("/Parent", "/P", "/Pg", "/Prev", "/Last", "/Dest", "/D", "/SD"):
                    continue
                stack.append(v)
        elif isinstance(o, pikepdf.Array):
            stack.extend(o)
    return out


def _fix_filespecs(pdf, ir: DocumentIR, changes) -> None:
    """PDF/UA-1 7.11-1: a file specification of an embedded file needs non-empty /F and /UF. The missing one is
    filled from the other (same file name; /F as an ASCII form of the name)."""
    import unicodedata
    for fs in _filespecs(pdf):
        f_name = pdf_text(fs.get("/F")) if fs.get("/F") is not None else ""
        uf_name = pdf_text(fs.get("/UF")) if fs.get("/UF") is not None else ""
        if not f_name and not uf_name:
            ir.add_issue("write.filespec_unnamed", "embedded file without a file name (/F, /UF); a name cannot be "
                         "derived", Severity.WARNING, stage="write", requirement_ids=["ROB-04"])
            continue
        done = False
        if not uf_name:
            fs.UF = pikepdf.String(f_name)
            changes["filespec_uf_added"] += 1
            done = True
        if not f_name:
            ascii_name = unicodedata.normalize("NFKD", uf_name).encode("ascii", "ignore").decode() or "attachment"
            fs.F = pikepdf.String(ascii_name)
            changes["filespec_f_added"] += 1
            done = True
        ef = fs.EF
        if "/UF" not in ef and "/F" in ef:
            ef.UF = ef.F
        if done:
            ir.add_decision(stage="write", rule="writer.filespec.names", outcome="completed",
                            reason="file specification of an embedded file completed with /F and /UF (PDF/UA-1 7.11-1)",
                            features={"file": uf_name or f_name})


PATH_CONSTRUCT = {"m", "l", "c", "v", "y", "h", "re"}
PATH_PAINT = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"}


def _mc_without_mcid(ins) -> bool:
    """BMC, or BDC with an inline property list that has no /MCID (a named property resource is left alone)."""
    name = str(ins.operator)
    if name == "BMC":
        return True
    if name == "BDC" and len(ins.operands) >= 2:
        props = ins.operands[1]
        return isinstance(props, pikepdf.Dictionary) and "/MCID" not in props
    return False


def _fix_empty_paint(pdf, ir: DocumentIR, changes) -> None:
    for owner, res, is_page in list(_streams(pdf)):
        try:
            ops = _parse(owner, is_page)
        except Exception:
            continue
        state, drop = "page", set()
        for i, ins in enumerate(ops):
            name = str(ins.operator)
            if name == "BT":
                state = "text"
            elif name == "ET":
                state = "page"
            elif name in PATH_CONSTRUCT:
                if state == "page":
                    state = "path"
            elif name in PATH_PAINT:
                if state == "path":
                    state = "page"
                elif state == "page":
                    drop.add(i)
        if not drop:
            continue
        # keep everything except the dropped operators; a marked-content sequence without MCID whose whole
        # content was dropped (BDC <dropped...> EMC) goes as well
        cleaned: list = []   # (original index, instruction)
        emptied = 0
        for i, ins in enumerate(ops):
            if i in drop:
                continue
            if str(ins.operator) == "EMC" and cleaned and _mc_without_mcid(cleaned[-1][1]):
                start = cleaned[-1][0]
                if all(j in drop for j in range(start + 1, i)) and i > start + 1:
                    cleaned.pop()
                    emptied += 1
                    continue
            cleaned.append((i, ins))
        _write(pdf, owner, is_page, [ins for _, ins in cleaned])
        changes["empty_path_paint_removed"] += len(drop)
        changes["empty_marked_content_removed"] += emptied
    if changes.get("empty_path_paint_removed"):
        ir.add_decision(stage="write", rule="writer.content.empty_path_paint", outcome="removed",
                        reason="path-painting operators without a current path (paint nothing; not allowed by "
                               "ISO 32000-2 8.2) removed",
                        features={"operators": changes["empty_path_paint_removed"],
                                  "empty_marked_content": changes["empty_marked_content_removed"]})


# ---------------------------------------------------------------------------
# 7.21.4.1-1 embed missing font programs
# ---------------------------------------------------------------------------

_FONT_DIRS = ["/System/Library/Fonts/Supplemental", "/System/Library/Fonts", "/Library/Fonts",
              str(Path.home() / "Library/Fonts"), "/usr/share/fonts", "/usr/local/share/fonts",
              str(Path.home() / ".fonts"), "C:/Windows/Fonts"]
_font_index: Optional[dict[str, Path]] = None


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _system_fonts() -> dict[str, Path]:
    """PostScript name and 'family,style' (normalised) -> font file; TrueType outlines only."""
    global _font_index
    if _font_index is not None:
        return _font_index
    from fontTools.ttLib import TTFont
    idx: dict[str, Path] = {}
    extra = os.environ.get("PDFA11Y_FONT_DIRS", "")
    for d in [*filter(None, extra.split(os.pathsep)), *_FONT_DIRS]:
        if not os.path.isdir(d):
            continue
        for root, _, files in os.walk(d):
            for fn in files:
                if not fn.lower().endswith(".ttf"):
                    continue
                p = Path(root) / fn
                try:
                    f = TTFont(p, lazy=True, fontNumber=0)
                    if "glyf" not in f:
                        continue
                    nm = f["name"]
                    ps = nm.getDebugName(6) or ""
                    fam = nm.getDebugName(1) or ""
                    sub = nm.getDebugName(2) or ""
                    f.close()
                except Exception:
                    continue
                if ps:
                    idx.setdefault(_norm(ps), p)
                if fam:
                    idx.setdefault(_norm(fam + sub if sub.lower() not in ("regular", "normal", "roman") else fam), p)
    _font_index = idx
    return idx


_WINANSI: Optional[dict[int, str]] = None


def _encoding_map(enc) -> Optional[dict[int, str]]:
    """code -> unicode for the simple-font encodings we can embed against."""
    global _WINANSI
    if _WINANSI is None:
        _WINANSI = {i: bytes([i]).decode("cp1252", errors="ignore") for i in range(32, 256)}
        _WINANSI = {k: v for k, v in _WINANSI.items() if v}
    if enc == N.WinAnsiEncoding or enc is None:
        return dict(_WINANSI)
    if enc == N.MacRomanEncoding:
        return {i: bytes([i]).decode("mac_roman") for i in range(32, 256)}
    return None


def _used_codes(pdf) -> dict[tuple, set[int]]:
    used: dict[tuple, set[int]] = defaultdict(set)
    for owner, res, is_page in _streams(pdf):
        fonts = res.get("/Font") or {}
        cur = None
        try:
            ops = _parse(owner, is_page)
        except Exception:
            continue
        for o, op in ops:
            name = str(op)
            if name == "Tf" and o:
                f = fonts.get(str(o[0]))
                cur = f.objgen if isinstance(f, pikepdf.Dictionary) and f.is_indirect else None
            elif cur is not None and name in ("Tj", "TJ", "'", '"'):
                for s in _strings(o, name):
                    used[cur].update(s)
    return used


def _has_program(fd) -> bool:
    return isinstance(fd, pikepdf.Dictionary) and any(k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3"))


def _base(name: str) -> str:
    return re.sub(r"^[A-Z]{6}\+", "", name.lstrip("/"))


def _widths_ok(font, codes: set[int], width_of) -> bool:
    fc = int(font.get("/FirstChar", 0))
    ws = list(font.get("/Widths") or [])
    for c in codes:
        if not 0 <= c - fc < len(ws):
            return False
        w = width_of(c)
        if w is None or abs(float(ws[c - fc]) - w) > 1.0:
            return False
    return True


def _program_widths(data: bytes, cmap_of_code):
    """Advance width (1/1000 em) of the glyph the font program shows for a code; None if it has no outline.

    Office subsets keep cmap and hmtx entries for glyphs whose outlines were removed - such a glyph would
    render as nothing, so it counts as missing (spaces excepted).
    """
    from fontTools.ttLib import TTFont
    f = TTFont(io.BytesIO(data))
    upm = f["head"].unitsPerEm
    cmap = f.getBestCmap() or {}
    hmtx = f["hmtx"]
    glyf = f["glyf"] if "glyf" in f else None

    def width(code: int) -> Optional[float]:
        u = cmap_of_code(code)
        g = cmap.get(ord(u)) if u else None
        if g is None:
            return None
        if glyf is not None and not u.isspace():
            gl = glyf[g]
            if getattr(gl, "numberOfContours", 0) == 0:
                return None
        return hmtx[g][0] * 1000.0 / upm
    return f, width


def _embed_missing_fonts(pdf, ir: DocumentIR, changes) -> None:
    used = _used_codes(pdf)
    if not used:
        return
    fonts = {o.objgen: o for o in pdf.objects if isinstance(o, pikepdf.Dictionary) and o.get("/Type") == N.Font
             and o.is_indirect}
    embedded_tt = [f for f in fonts.values() if f.get("/Subtype") == N.TrueType and _has_program(f.get("/FontDescriptor"))
                   and "/FontFile2" in f.FontDescriptor]
    from pdfa11y.adapters.writer import std_fonts
    dr_fonts = _dr_font_objgens(pdf)
    _unshare_descriptors(pdf, fonts, used, changes)
    for og, codes in used.items():
        f = fonts.get(og)
        if f is None or _has_program(f.get("/FontDescriptor")):
            continue
        if f.get("/Subtype") == N.Type1 and std_fonts.substitute_for(str(f.get("/BaseFont", ""))):
            _embed_standard(pdf, ir, f, codes, dr_fonts, changes)  # D30: Helvetica/Times/Courier -> Liberation
            continue
        if f.get("/Subtype") != N.TrueType:
            continue
        all_codes = codes
        codes = {c for c in codes if c != 32} or codes  # a space needs no outline, but keep it if it is all there is
        enc = _encoding_map(f.get("/Encoding"))
        fd = f.get("/FontDescriptor")
        if enc is None or not isinstance(fd, pikepdf.Dictionary) or int(fd.get("/Flags", 32)) & 4:
            ir.add_issue("write.font_not_embedded", f"{f.get('/BaseFont')}: symbolic or custom-encoded font is not "
                         "embedded and cannot be repaired automatically", Severity.ERROR, stage="write",
                         requirement_ids=["ROB-04"])
            continue
        name = _base(str(f.get("/BaseFont", "")))
        if _same_family(f, name, codes, enc, embedded_tt, changes):
            continue
        if _from_system(pdf, f, name, codes, enc, changes):
            continue
        if std_fonts.substitute_for(name) and _embed_standard(pdf, ir, f, all_codes, dr_fonts, changes, report=False):
            continue  # Arial/Times New Roman/Courier New not installed: Liberation (D30)
        ir.add_issue("write.font_not_embedded", f"font program of {name} is not embedded and no identical font is "
                     "available (re-export the source with embedded fonts)", Severity.ERROR, stage="write",
                     requirement_ids=["ROB-04"])
        changes["fonts_not_embeddable"] += 1


def _unshare_descriptors(pdf, fonts: dict, used: dict, changes) -> None:
    """D61: two non-embedded fonts can share one FontDescriptor (01030000000038: /TT0 and /TT1 ArialMT with different
    /Widths). The subset embedded for the first font would then also serve the second, which shows other glyphs:
    missing glyphs and wrong widths (PDF/UA-1 7.21.4.1-2, 7.21.5-1). Each shown font gets its own descriptor copy
    before embedding, so it gets its own subset."""
    owner: dict = {}
    for og in used:
        f = fonts.get(og)
        fd = f.get("/FontDescriptor") if f is not None else None
        if not isinstance(fd, pikepdf.Dictionary) or not fd.is_indirect or _has_program(fd):
            continue
        if fd.objgen not in owner:
            owner[fd.objgen] = og
            continue
        f.FontDescriptor = pdf.make_indirect(pikepdf.Dictionary({k: fd[k] for k in fd.keys()}))
        changes["font_descriptors_unshared"] += 1


def _dr_font_objgens(pdf) -> set:
    """Font objects of the AcroForm default resources: the viewer sets newly typed form text with them."""
    af = pdf.Root.get("/AcroForm")
    dr = af.get("/DR") if isinstance(af, pikepdf.Dictionary) else None
    fonts = dr.get("/Font") if isinstance(dr, pikepdf.Dictionary) else None
    return {f.objgen for f in (fonts.values() if isinstance(fonts, pikepdf.Dictionary) else [])
            if isinstance(f, pikepdf.Dictionary) and f.is_indirect}


def _embed_standard(pdf, ir: DocumentIR, f, codes: set[int], dr_fonts: set, changes, report: bool = True) -> bool:
    """Embed the Liberation substitute of a standard font if every shown glyph keeps its width (D30)."""
    from pdfa11y.adapters.writer import std_fonts
    name = _base(str(f.get("/BaseFont", "")))
    reason, plan = std_fonts.check(f, codes)
    if reason:
        if report:
            ir.add_issue("write.font_not_embedded", f"{name}: standard font is not embedded; substitute not used "
                         f"({reason})", Severity.ERROR, stage="write", requirement_ids=["ROB-04"])
            changes["fonts_not_embeddable"] += 1
        return False
    target = f
    if f.objgen in dr_fonts:  # keep the form default font as it is; only the rendering streams get the subset
        target = pdf.make_indirect(pikepdf.Dictionary({k: f[k] for k in f.keys()}))
        for _owner, res, _ in _streams(pdf):
            fr = res.get("/Font") if isinstance(res, pikepdf.Dictionary) else None
            for key in (list(fr.keys()) if isinstance(fr, pikepdf.Dictionary) else []):
                v = fr.get(key)
                if isinstance(v, pikepdf.Dictionary) and v.is_indirect and v.objgen == f.objgen:
                    fr[key] = target
    try:
        std_fonts.embed(pdf, target, plan)
    except Exception as exc:  # noqa: BLE001 - leave the font as it was
        ir.add_issue("write.font_not_embedded", f"{name}: substitute could not be embedded ({exc})", Severity.ERROR,
                     stage="write", requirement_ids=["ROB-04"])
        changes["fonts_not_embeddable"] += 1
        return False
    changes["fonts_embedded_substitute"] += 1
    ir.add_decision(stage="write", rule="writer.font.substitute", outcome=plan["stem"],
                    reason=f"{name} was not embedded (PDF/UA-1 7.21.4.1); metric-compatible substitute embedded, "
                           f"all {len(codes)} shown codes keep their advance width",
                    features={"font": name, "substitute": plan["stem"], "codes": len(codes),
                              "form_default_font_kept": target is not f})
    return True


def _same_family(f, name: str, codes: set[int], enc: dict, candidates: list, changes) -> bool:
    """Point a non-embedded font at an embedded subset of the same font in the file (e.g. Acrobat page stamps)."""
    fd = f.FontDescriptor
    for g in candidates:
        gname = _base(str(g.get("/BaseFont", "")))
        gfam, _, gstyle = gname.partition("-")
        if not (gname == name or (gfam == name and gstyle.lower() in ("norm", "regular", "roman", "book", "normal"))):
            continue
        gfd = g.FontDescriptor
        if int(gfd.get("/FontWeight", 400)) != int(fd.get("/FontWeight", 400)) or \
                float(gfd.get("/ItalicAngle", 0)) != float(fd.get("/ItalicAngle", 0)):
            continue
        if _encoding_map(g.get("/Encoding")) != enc:
            continue
        try:
            _, width = _program_widths(gfd.FontFile2.read_bytes(), lambda c: enc.get(c))
        except Exception:
            continue
        if not _widths_ok(f, codes, width):
            continue
        f.BaseFont = g.BaseFont
        f.FontDescriptor = gfd
        changes["fonts_embedded_same_family"] += 1
        return True
    return False


def _from_system(pdf, f, name: str, codes: set[int], enc: dict, changes) -> bool:
    try:
        from fontTools import subset
        from fontTools.ttLib import TTFont
    except Exception:
        return False
    idx = _system_fonts()
    path = idx.get(_norm(name)) or idx.get(_norm(name.replace(",", "")))
    if path is None:
        return False
    data = path.read_bytes()
    try:
        tt, width = _program_widths(data, lambda c: enc.get(c))
    except Exception:
        return False
    fs_type = int(getattr(tt["OS/2"], "fsType", 0)) if "OS/2" in tt else 0
    if fs_type & 0x0002 or fs_type & 0x0200:  # restricted licence / bitmap embedding only
        return False
    if not _widths_ok(f, codes, width):
        return False
    unicodes = sorted({ord(enc[c]) for c in codes if c in enc} | {32})
    opts = subset.Options()
    opts.layout_features = []
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    opts.recalc_bounds = True
    opts.drop_tables += ["DSIG", "GSUB", "GPOS", "GDEF", "kern", "morx", "feat"]
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=unicodes)
    sub.subset(tt)
    buf = io.BytesIO()
    tt.save(buf)
    prog = buf.getvalue()
    ps = tt["name"].getDebugName(6) or name
    tag = "".join(chr(65 + b % 26) for b in hashlib.sha256((ps + ",".join(map(str, unicodes))).encode()).digest()[:6])
    new_name = N(f"/{tag}+{re.sub(r'[^A-Za-z0-9-]', '', ps)}")
    stream = pdf.make_stream(prog)
    stream.Length1 = len(prog)
    fd = f.FontDescriptor
    fd.FontFile2 = stream
    fd.FontName = new_name
    f.BaseFont = new_name
    changes["fonts_embedded_from_system"] += 1
    return True
