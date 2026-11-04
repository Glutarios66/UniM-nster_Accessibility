"""Stage 5 - PDF structure construction and remediation (pikepdf).

Two modes:

* ``rebuild``: content streams are re-marked from the IR (existing MCIDs and
  artifact markers are replaced), a new StructTreeRoot/ParentTree is built.
* ``preserve``: an existing *usable* structure tree is kept; the writer only
  applies IR changes that are grounded to existing structure elements
  (role, /Alt, /Lang, /ActualText) plus document-level repairs.

``auto`` picks preserve when the IR's proposed elements originate from the
existing structure (structure adapter ``existing_tags``), otherwise rebuild.

The writer never claims PDF/UA conformance; see conformance_gate.py.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal, Optional

import pikepdf

from pdfa11y.adapters.layout.grounded import extract_char_maps, parse_page_ops, content_digest
from pdfa11y.adapters.writer.content_tagger import Owner, TextClaim, tag_page
from pdfa11y.ir.models import DocumentIR, Element, PageIR, Role, Severity
from pdfa11y.pdfutil import pdf_text
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus


class WriterParams(AdapterParams):
    mode: Literal["auto", "rebuild", "preserve", "metadata"] = "auto"
    target: Literal["pdfua1"] = "pdfua1"  # writer semantics target (PDF 1.7 structure types)
    set_display_doc_title: bool = True
    set_tabs_order: bool = True
    figure_bbox: bool = True
    write_mapping_report: bool = True
    generate_bookmarks: bool = True


class GroundingError(RuntimeError):
    pass


class PikePDFStructWriter(StageAdapter):
    name = "pikepdf_struct_writer"
    stage = Stage.WRITE
    version = "1.0"
    description = "Writes StructTreeRoot, marked content (MCIDs), ParentTree, attributes and metadata with pikepdf."
    Params = WriterParams

    def run(self, ir: Optional[DocumentIR], ctx, params: WriterParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        mode = params.mode
        if mode == "auto":
            from_existing = [e for e in ir.elements.values() if e.existing_objgen is not None]
            mode = "preserve" if (ir.tagging.usable and from_existing and
                                  len(from_existing) >= 0.9 * max(1, len(ir.elements) - 1)) else "rebuild"
            ir.add_decision(stage="write", rule="writer.mode.auto", outcome=mode,
                            reason="IR elements derive from a usable existing structure tree" if mode == "preserve"
                            else "IR structure was (re)inferred; existing tags (if any) are replaced",
                            features={"usable_existing": ir.tagging.usable, "from_existing": len(from_existing)})
        out_path = ctx.path("output.pdf")
        with pikepdf.open(ctx.working_pdf) as pdf:
            if mode == "rebuild":
                report = _rebuild(pdf, ir, ctx, params)
            elif mode == "metadata":
                report = {"mode": "metadata", "note": "document-level fixes only; content and structure untouched"}
            else:
                report = _preserve(pdf, ir, params)
            _document_level(pdf, ir, params, report)
            pdf.save(out_path, fix_metadata_version=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
        ctx.output_pdf = out_path
        artifacts = {"output_pdf": out_path}
        if params.write_mapping_report:
            mp = ctx.path("write_mapping.json")
            mp.write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8")
            artifacts["write_mapping"] = mp
        status = StageStatus.OK
        if report.get("unsplittable_conflicts") or report.get("default_artifact_text_ops"):
            status = StageStatus.PARTIAL
        ir.stage_state["write.mode"] = mode
        ir.stage_state["write.summary"] = {k: v for k, v in report.items() if not isinstance(v, (dict, list))}
        return StageResult(ir=ir, status=status, artifacts=artifacts,
                           summary=f"mode={mode}, struct_elems={report.get('struct_elems')}, mcids={report.get('mcids')}, "
                                   f"split_ops={report.get('split_ops', 0)}, conflicts={report.get('unsplittable_conflicts', 0)}",
                           counts={k: v for k, v in report.items() if isinstance(v, int)})


# ---------------------------------------------------------------------------
# rebuild mode
# ---------------------------------------------------------------------------


def _owner_for(el: Element) -> Owner:
    if el.role == Role.ARTIFACT:
        a = el.artifact
        return Owner("A", el.id, "Artifact", a.type if a else "Layout", a.subtype if a else None)
    tag = el.role.value
    return Owner("S", el.id, tag)


def _remove_existing_structure(pdf: pikepdf.Pdf) -> int:
    removed = 0
    if "/StructTreeRoot" in pdf.Root:
        del pdf.Root["/StructTreeRoot"]
        removed = 1
    for page in pdf.pages:
        if "/StructParents" in page.obj:
            del page.obj["/StructParents"]
        for a in page.obj.get("/Annots", []) or []:
            if isinstance(a, pikepdf.Dictionary) and "/StructParent" in a:
                del a["/StructParent"]
    return removed


def _rebuild(pdf: pikepdf.Pdf, ir: DocumentIR, ctx, params: WriterParams) -> dict[str, Any]:
    spans = ir.span_index()
    graphics = ir.graphic_index()
    annots = ir.annotation_index()
    report: dict[str, Any] = {"mode": "rebuild", "existing_tree_removed": _remove_existing_structure(pdf)}

    # 1. claims per page from IR content references (the ONLY source of grounding)
    text_claims: dict[int, dict[int, list[TextClaim]]] = defaultdict(lambda: defaultdict(list))
    unit_claims: dict[int, dict[int, tuple[int, Owner, int]]] = defaultdict(dict)
    owner_cache: dict[str, Owner] = {}
    for el in ir.elements.values():
        if not el.content:
            continue
        owner = owner_cache.setdefault(el.id, _owner_for(el))
        for ref in el.content:
            if ref.kind == "span":
                s = spans[ref.ref_id]
                text_claims[s.page][s.op_index].append(TextClaim(s.char_start, s.char_end, owner, ref.seq))
            elif ref.kind == "graphic":
                g = graphics[ref.ref_id]
                prev = unit_claims[g.page].get(g.op_start)
                if prev is not None and prev[1] != owner:
                    ir.add_issue("write.graphic_conflict", f"graphic unit {g.op_start} claimed twice", Severity.WARNING,
                                 stage="write", page=g.page)
                unit_claims[g.page][g.op_start] = (max(g.op_end, prev[0] if prev else g.op_end), owner, ref.seq)

    # 2. re-derive per-glyph byte maps and verify alignment with the IR
    char_maps = extract_char_maps(ctx.working_pdf)
    fragments_by_page: dict[int, list] = {}
    totals = defaultdict(int)
    warnings: list[str] = []
    for pi, page in enumerate(pdf.pages):
        ops = parse_page_ops(page)
        digest, cmap = char_maps[pi]
        ir_page: PageIR = ir.pages[pi]
        if ir_page.content_digest and ir_page.content_digest != digest:
            raise GroundingError(f"page {pi}: content stream differs from the analysed one; refusing to write")
        if content_digest(ops) != digest:
            raise GroundingError(f"page {pi}: operator parse mismatch")
        res = tag_page(ops, text_claims.get(pi, {}), unit_claims.get(pi, {}), cmap, strip_existing=True)
        page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(res.ops))
        fragments_by_page[pi] = res.fragments
        totals["split_ops"] += res.split_ops
        totals["unsplittable_conflicts"] += res.unsplittable_conflicts
        totals["default_artifact_ops"] += res.default_artifact_ops
        totals["default_artifact_text_ops"] += res.default_artifact_text_ops
        totals["stripped_existing_mc"] += res.stripped_mc
        warnings.extend(f"page {pi}: {w}" for w in res.warnings)
    if totals["default_artifact_text_ops"]:
        ir.add_issue("write.untagged_text_as_artifact",
                     f"{totals['default_artifact_text_ops']} text operators had no semantic owner and were marked as artifacts",
                     Severity.ERROR, stage="write", requirement_ids=["PER-03", "PER-09"])
    for w in warnings[:50]:
        ir.add_issue("write.warning", w, Severity.WARNING, stage="write")

    # 3. structure elements
    frags_by_el: dict[str, list[tuple[int, int, int]]] = defaultdict(list)  # eid -> [(seq, page, mcid)]
    for pi, frs in fragments_by_page.items():
        for f in frs:
            frags_by_el[f.owner.eid].append((f.seq, pi, f.mcid))
    page_objs = [p.obj for p in pdf.pages]
    stroot = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructTreeRoot))
    se_obj: dict[str, pikepdf.Dictionary] = {}

    memo: dict[str, Optional[int]] = {}

    def min_seq(eid: str) -> Optional[int]:
        if eid in memo:
            return memo[eid]
        el = ir.elements[eid]
        vals = [f[0] for f in frags_by_el.get(eid, [])] + [r.seq for r in el.content if r.kind == "annotation"]
        for c in el.children:
            if ir.elements[c].role != Role.ARTIFACT:
                v = min_seq(c)
                if v is not None:
                    vals.append(v)
        memo[eid] = min(vals) if vals else None
        return memo[eid]

    parent_tree: dict[int, Any] = {}
    dropped: list[str] = []
    next_key = len(pdf.pages)
    objr_count = 0
    mapping: dict[str, Any] = {}

    def build(eid: str, parent: pikepdf.Object) -> Optional[pikepdf.Dictionary]:
        nonlocal next_key, objr_count
        el = ir.elements[eid]
        if el.role == Role.ARTIFACT:
            return None
        role = "Document" if eid == ir.root_id else el.role.value
        if (el.content and not frags_by_el.get(eid) and not any(r.kind == "annotation" for r in el.content)
                and not any(min_seq(c) is not None for c in el.children if ir.elements[c].role != Role.ARTIFACT)):
            # all of its glyphs were assigned to another element (unsplittable operator): do not emit an empty tag
            dropped.append(eid)
            return None
        d = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructElem, S=pikepdf.Name("/" + role), P=parent))
        se_obj[eid] = d
        frs = sorted(frags_by_el.get(eid, []))
        first_page = frs[0][1] if frs else (el.pages[0] if el.pages else None)
        if first_page is not None:
            d.Pg = page_objs[first_page]
        _attributes(d, el, ir, params)
        items: list[tuple[float, Any]] = []
        for seq, pi, mcid in frs:
            if pi == first_page:
                items.append((seq, mcid))
            else:
                items.append((seq, pikepdf.Dictionary(Type=pikepdf.Name.MCR, Pg=page_objs[pi], MCID=mcid)))
        for ref in el.content:
            if ref.kind == "annotation":
                a = annots[ref.ref_id]
                annot_obj = page_objs[a.page].Annots[a.annot_index]
                if not annot_obj.is_indirect:
                    ir.add_issue("write.annot_not_indirect", f"annotation {a.id} is not indirect; cannot reference",
                                 Severity.WARNING, stage="write", page=a.page)
                    continue
                annot_obj.StructParent = next_key
                parent_tree[next_key] = d
                next_key += 1
                objr_count += 1
                if "/Contents" not in annot_obj or not pdf_text(annot_obj.get("/Contents")).strip():
                    desc = el.alt or el.text.strip() or a.uri or a.dest or a.subtype
                    annot_obj.Contents = pikepdf.String(desc[:500])
                items.append((ref.seq, pikepdf.Dictionary(Type=pikepdf.Name.OBJR, Obj=annot_obj, Pg=page_objs[a.page])))
        has_direct = bool(items)
        child_items = []
        last_key = None
        for c in el.children:
            cel = ir.elements[c]
            if cel.role == Role.ARTIFACT:
                continue
            cd = build(c, d)
            if cd is None:
                continue
            k = min_seq(c)
            if k is None:
                k = (last_key + 1e-3) if last_key is not None else -1
            last_key = k
            child_items.append((k, cd))
        if has_direct:
            merged = sorted(items + child_items, key=lambda t: t[0])  # mixed content: order by reading sequence
        else:
            merged = child_items  # pure container: explicit IR child order IS the logical reading order
        kids = [v for _, v in merged]
        if len(kids) == 1:
            d.K = kids[0]
        elif kids:
            d.K = pikepdf.Array(kids)
        mapping[eid] = {"role": role, "mcids": [[pi, m] for _, pi, m in frs],
                        "objgen": list(d.objgen)}
        return d

    if ir.root_id is None:
        raise GroundingError("IR has no root element")
    root_el = build(ir.root_id, stroot)
    stroot.K = root_el

    # 4. ParentTree: page arrays (index = MCID) + annotation keys
    for pi, frs in fragments_by_page.items():
        if not frs:
            continue
        arr = [None] * (max(f.mcid for f in frs) + 1)
        for f in frs:
            arr[f.mcid] = se_obj.get(f.owner.eid)
        if any(v is None for v in arr):
            raise GroundingError(f"page {pi}: MCID without structure element")
        page_objs[pi].StructParents = pi
        parent_tree[pi] = pdf.make_indirect(pikepdf.Array(arr))
    nums = pikepdf.Array()
    for k in sorted(parent_tree):
        nums.append(k)
        nums.append(parent_tree[k])
    stroot.ParentTree = pdf.make_indirect(pikepdf.Dictionary(Nums=nums))
    stroot.ParentTreeNextKey = next_key
    pdf.Root.StructTreeRoot = stroot

    # 5. annotations not represented in the IR structure (non-link, widgets...)
    untagged = 0
    for pi, page in enumerate(pdf.pages):
        for a in page.obj.get("/Annots", []) or []:
            if not isinstance(a, pikepdf.Dictionary) or "/StructParent" in a:
                continue
            sub = str(a.get("/Subtype", ""))
            if sub in ("/Popup",):
                continue
            if not a.is_indirect:
                untagged += 1
                continue
            role = "/Form" if sub == "/Widget" else "/Annot"
            el = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructElem, S=pikepdf.Name(role), P=root_el,
                                                      Pg=page.obj, K=pikepdf.Dictionary(Type=pikepdf.Name.OBJR, Obj=a, Pg=page.obj)))
            if "/Contents" not in a and sub != "/Widget":
                a.Contents = pikepdf.String(sub.lstrip("/") + " annotation")
            a.StructParent = next_key
            nums.append(next_key); nums.append(el)
            next_key += 1
            k = root_el.get("/K")
            if isinstance(k, pikepdf.Array):
                k.append(el)
            elif k is not None:
                root_el.K = pikepdf.Array([k, el])
            else:
                root_el.K = el
            untagged += 1
            ir.add_issue("write.annotation_generic_tag", f"{sub} annotation on page {pi} tagged generically as {role[1:]}",
                         Severity.WARNING, stage="write", page=pi, requirement_ids=["OPE-07"])
    stroot.ParentTreeNextKey = next_key
    if dropped:
        ir.add_issue("write.elements_without_content", f"{len(dropped)} elements lost all content to unsplittable "
                     f"operators and were not written: {dropped[:10]}", Severity.WARNING, stage="write",
                     requirement_ids=["PER-09"])
    report["dropped_empty_elements"] = len(dropped)
    report.update({
        "struct_elems": len(se_obj), "mcids": sum(len(f) for f in fragments_by_page.values()), "objr": objr_count,
        "generic_annotations": untagged, **dict(totals), "elements": mapping,
    })
    return report


def _attributes(d: pikepdf.Dictionary, el: Element, ir: DocumentIR, params: WriterParams) -> None:
    if el.alt:
        d.Alt = pikepdf.String(el.alt)
    if el.actual_text:
        d.ActualText = pikepdf.String(el.actual_text)
    if el.expansion:
        d.E = pikepdf.String(el.expansion)
    if el.lang and el.lang != ir.metadata.lang:
        d.Lang = pikepdf.String(el.lang)
    if el.title:
        d.T = pikepdf.String(el.title)
    attrs = []
    if el.role == Role.FIGURE and params.figure_bbox and el.bbox is not None and el.pages:
        bb = _to_user_space(el.bbox, ir.pages[el.pages[0]])
        attrs.append(pikepdf.Dictionary(O=pikepdf.Name.Layout, BBox=pikepdf.Array([round(v, 2) for v in bb]),
                                        Placement=pikepdf.Name.Block))
    if el.role in (Role.TH, Role.TD) and el.table_cell is not None:
        tc = el.table_cell
        a: dict[str, Any] = {"/O": pikepdf.Name.Table}
        if el.role == Role.TH and tc.scope:
            a["/Scope"] = pikepdf.Name("/" + tc.scope)
        if tc.row_span > 1:
            a["/RowSpan"] = tc.row_span
        if tc.col_span > 1:
            a["/ColSpan"] = tc.col_span
        if len(a) > 1:
            attrs.append(pikepdf.Dictionary(a))
    if el.role == Role.L:
        num = (el.list_info.numbering if el.list_info else None) or el.attributes.get("ListNumbering")
        if num and num not in ("Unordered", "Ordered"):
            attrs.append(pikepdf.Dictionary(O=pikepdf.Name.List, ListNumbering=pikepdf.Name("/" + num)))
    if attrs:
        d.A = attrs[0] if len(attrs) == 1 else pikepdf.Array(attrs)


def _to_user_space(b, page: PageIR) -> tuple[float, float, float, float]:
    x0m, y0m, x1m, y1m = page.mediabox
    pts = [(b.x0, b.y0), (b.x1, b.y1)]
    out = []
    rot = page.layout_rotation
    for x, y in pts:
        if rot == 90:
            out.append((x1m - y, x + y0m))
        elif rot == 180:
            out.append((x1m - x, y1m - y))
        elif rot == 270:
            out.append((y + x0m, y1m - x))
        else:
            out.append((x + x0m, y + y0m))
    xs, ys = [p[0] for p in out], [p[1] for p in out]
    return (min(xs), min(ys), max(xs), max(ys))


# ---------------------------------------------------------------------------
# preserve mode
# ---------------------------------------------------------------------------


def _preserve(pdf: pikepdf.Pdf, ir: DocumentIR, params: WriterParams) -> dict[str, Any]:
    by_objgen: dict[tuple[int, int], pikepdf.Object] = {}
    root = pdf.Root.get("/StructTreeRoot")
    if root is None:
        raise GroundingError("preserve mode requested but document has no StructTreeRoot")
    changes = defaultdict(int)
    to_artifact: list = []
    orig = {e.existing_objgen: e for e in ir.original_elements.values() if e.existing_objgen}
    for el in ir.elements.values():
        og = el.existing_objgen
        if og is None:
            if el.role != Role.ARTIFACT and el.content:
                changes["ungrounded_new_elements_skipped"] += 1
            continue
        try:
            obj = pdf.get_object(og)
        except Exception:
            ir.add_issue("write.preserve_missing_object", f"element {el.id}: object {og} not found", Severity.WARNING,
                         stage="write")
            continue
        o = orig.get(og)
        if el.role == Role.ARTIFACT and el.attributes.get("convert_to_artifact"):
            to_artifact.append((el, obj))
            continue
        if o is not None and el.role != o.role and el.role != Role.ARTIFACT:
            # role changes only for grounded, confident proposals; keep raw role in RoleMap semantics
            if el.confidence >= 0.7:
                obj.S = pikepdf.Name("/" + el.role.value)
                changes["role_changes"] += 1
            else:
                changes["role_changes_rejected_low_confidence"] += 1
        if el.alt and (o is None or el.alt != o.alt):
            obj.Alt = pikepdf.String(el.alt)
            changes["alt_set"] += 1
        if el.actual_text and (o is None or el.actual_text != o.actual_text):
            obj.ActualText = pikepdf.String(el.actual_text)
            changes["actual_text_set"] += 1
        if el.lang and el.lang != ir.metadata.lang and (o is None or el.lang != o.lang):
            obj.Lang = pikepdf.String(el.lang)
            changes["lang_set"] += 1
        by_objgen[og] = obj
    from pdfa11y.adapters.writer.content_tagger import artifact_untagged_graphics, mcids_to_artifact
    _convert_to_artifacts(pdf, ir, to_artifact, root, changes)
    _tag_untagged_annotations(pdf, ir, root, changes)
    for pi, page in enumerate(pdf.pages):
        new_ops, wrapped, untagged_text = artifact_untagged_graphics(parse_page_ops(page))
        if wrapped:
            page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(new_ops))
            changes["untagged_graphics_marked_artifact"] += wrapped
        if untagged_text:
            changes["untagged_text_ops_left"] += untagged_text
            ir.add_issue("write.preserve_untagged_text", f"page {pi}: {untagged_text} text operators outside the "
                         "existing structure were left untouched", Severity.ERROR, stage="write", page=pi,
                         requirement_ids=["PER-06"])
    if changes.get("ungrounded_new_elements_skipped"):
        ir.add_issue("write.preserve_new_elements", f"{changes['ungrounded_new_elements_skipped']} proposed elements are "
                     "not part of the existing tree and were not written in preserve mode", Severity.WARNING, stage="write")
    return {"mode": "preserve", "struct_elems": ir.tagging.struct_elem_count, "mcids": ir.tagging.mcid_count,
            **dict(changes)}


# ---------------------------------------------------------------------------
# document level
# ---------------------------------------------------------------------------


def _parent_tree_nums(root) -> pikepdf.Array:
    pt = root.get("/ParentTree")
    if pt is None:
        root.ParentTree = pikepdf.Dictionary(Nums=pikepdf.Array())
        pt = root.ParentTree
    if "/Nums" not in pt:
        # flatten a Kids-based number tree into a single Nums array (simple and valid)
        from pdfa11y.pdfutil import number_tree_items
        items = sorted(number_tree_items(pt), key=lambda kv: kv[0])
        nums = pikepdf.Array()
        for k, v in items:
            nums.append(k)
            nums.append(v)
        root.ParentTree = pikepdf.Dictionary(Nums=nums)
        pt = root.ParentTree
    return pt.Nums


def _detach(se) -> None:
    parent = se.get("/P")
    if parent is None:
        return
    k = parent.get("/K")
    if isinstance(k, pikepdf.Array):
        keep = [x for x in k if not (isinstance(x, pikepdf.Dictionary) and x.is_indirect and x.objgen == se.objgen)]
        parent.K = pikepdf.Array(keep)
    elif isinstance(k, pikepdf.Dictionary) and k.is_indirect and k.objgen == se.objgen:
        del parent["/K"]


def _convert_to_artifacts(pdf, ir: DocumentIR, items: list, root, changes) -> None:
    """Existing Figure tags verified as decorative: MCIDs -> /Artifact, struct elems detached."""
    from pdfa11y.adapters.writer.content_tagger import mcids_to_artifact
    if not items:
        return
    by_page: dict[int, set[int]] = defaultdict(set)
    for el, se in items:
        for pg, mcid in el.attributes.get("mcids", []):
            if pg is not None:
                by_page[pg].add(mcid)
        _detach(se)
    nums = _parent_tree_nums(root)
    for pi, mcids in by_page.items():
        page = pdf.pages[pi]
        new_ops, n = mcids_to_artifact(parse_page_ops(page), mcids)
        page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(new_ops))
        changes["existing_figures_converted_to_artifact"] += n
        sp = page.obj.get("/StructParents")
        if sp is not None:
            for i in range(0, len(nums) - 1, 2):
                if int(nums[i]) == int(sp) and isinstance(nums[i + 1], pikepdf.Array):
                    arr = nums[i + 1]
                    for m in mcids:
                        if m < len(arr):
                            arr[m] = None


def _tag_untagged_annotations(pdf, ir: DocumentIR, root, changes) -> None:
    """Add Link/Annot struct elements (OBJR) for annotations without StructParent."""
    spans = ir.span_index()
    by_mcid = {}
    for el in ir.elements.values():
        if el.existing_objgen:
            for pg, mcid in el.attributes.get("mcids", []):
                by_mcid[(pg, mcid)] = el.existing_objgen
    nums = None
    next_key = int(root.get("/ParentTreeNextKey", 0))
    for ir_page in ir.pages:
        page = pdf.pages[ir_page.index]
        annots = page.obj.get("/Annots") or []
        for a_ir in ir_page.annotations:
            if a_ir.annot_index >= len(annots):
                continue
            a = annots[a_ir.annot_index]
            if not isinstance(a, pikepdf.Dictionary) or "/StructParent" in a or a.get("/Subtype") == pikepdf.Name.Popup \
                    or not a.is_indirect:
                continue
            if nums is None:
                nums = _parent_tree_nums(root)
                existing_keys = [int(nums[i]) for i in range(0, len(nums) - 1, 2)]
                next_key = max([next_key, *[k + 1 for k in existing_keys]])
            inside = [s for s in ir_page.spans if a_ir.rect.contains_point(s.bbox.cx, s.bbox.cy, tol=1.0)]
            owners = {by_mcid.get((ir_page.index, s.existing_mcid)) for s in inside if s.existing_mcid is not None}
            owners.discard(None)
            parent = pdf.get_object(owners.pop()) if len(owners) == 1 else root.K if isinstance(root.K, pikepdf.Dictionary) else root
            is_link = a.get("/Subtype") == pikepdf.Name.Link
            role = pikepdf.Name.Link if is_link else (pikepdf.Name.Form if a.get("/Subtype") == pikepdf.Name.Widget else pikepdf.Name.Annot)
            se = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructElem, S=role, P=parent, Pg=page.obj,
                                                      K=pikepdf.Dictionary(Type=pikepdf.Name.OBJR, Obj=a, Pg=page.obj)))
            k = parent.get("/K")
            if isinstance(k, pikepdf.Array):
                k.append(se)
            elif k is not None:
                parent.K = pikepdf.Array([k, se])
            else:
                parent.K = se
            a.StructParent = next_key
            nums.append(next_key)
            nums.append(se)
            next_key += 1
            if "/Contents" not in a or not pdf_text(a.get("/Contents")).strip():
                text = " ".join(s.text for s in inside).strip()
                a.Contents = pikepdf.String((text or a_ir.uri or a_ir.subtype)[:500])
            changes["annotations_tagged"] += 1
    root.ParentTreeNextKey = next_key
    _ = spans


def _document_level(pdf: pikepdf.Pdf, ir: DocumentIR, params: WriterParams, report: dict) -> None:
    md = ir.metadata
    pdf.Root.MarkInfo = pikepdf.Dictionary(Marked=True, Suspects=False)
    if md.lang:
        pdf.Root.Lang = pikepdf.String(md.lang)
    else:
        ir.add_issue("write.no_language", "document language unknown; /Lang not set", Severity.ERROR, stage="write",
                     requirement_ids=["UND-01"])
    if params.set_display_doc_title:
        vp = pdf.Root.get("/ViewerPreferences")
        if vp is None:
            pdf.Root.ViewerPreferences = pikepdf.Dictionary(DisplayDocTitle=True)
        else:
            vp.DisplayDocTitle = True
    if params.set_tabs_order:
        for page in pdf.pages:
            if page.obj.get("/Annots"):
                page.obj.Tabs = pikepdf.Name.S
    with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as meta:
        if md.title:
            meta["dc:title"] = md.title
        if md.lang:
            meta["dc:language"] = [md.lang]
        # never write pdfuaid here: conformance identification is evidence-gated (conformance_gate)
        if "pdfuaid:part" in meta and not ir.stage_state.get("conformance.claim_allowed"):
            del meta["pdfuaid:part"]
            report["removed_unverified_pdfua_claim"] = True
    if md.title:
        pdf.docinfo["/Title"] = pikepdf.String(md.title)
    report["title"] = md.title
    report["lang"] = md.lang
    if params.generate_bookmarks:
        report["bookmarks_added"] = _bookmarks(pdf, ir)


def _bookmarks(pdf: pikepdf.Pdf, ir: DocumentIR) -> int:
    """Create an outline from headings when the document has none (navigation aid, OPE-05)."""
    if "/Outlines" in pdf.Root and pdf.Root.Outlines.get("/First") is not None:
        return 0
    heads = [(e.heading_level or e.role.heading_level, e) for e, _ in ir.walk()
             if e.role.heading_level and e.text.strip() and e.pages]
    if not heads:
        return 0
    n = 0
    with pdf.open_outline() as outline:
        stack: list[tuple[int, Any]] = []
        for lvl, e in heads:
            item = pikepdf.OutlineItem(e.text.strip()[:200], e.pages[0])
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            (stack[-1][1].children if stack else outline.root).append(item)
            stack.append((lvl, item))
            n += 1
    return n
