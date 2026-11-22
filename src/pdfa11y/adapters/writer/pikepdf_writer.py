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
import re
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
    # PDF/UA part: auto = PDF/UA-2 for PDF 2.0 input, PDF/UA-1 otherwise (see ua2.py)
    target: Literal["auto", "pdfua1", "pdfua2"] = "auto"
    set_display_doc_title: bool = True
    drop_cidsets: bool = True  # CIDSet is optional; Office exports often write incomplete ones (PDF/UA-1 7.21.4.2)
    set_tabs_order: bool = True
    figure_bbox: bool = True
    write_mapping_report: bool = True
    generate_bookmarks: bool = True
    ua_fixups: bool = True  # deterministic PDF/UA-1 repairs on the written file (ua_fixups.py)
    footnotes: bool = True  # preserve mode: Lbl for note numbers, Link + Ref from reference marks (footnotes.py)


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
        _revert_unconfirmed_candidates(ir)
        with pikepdf.open(ctx.working_pdf) as pdf:
            dead_removed = _remove_dead_links(pdf, ir) if mode == "rebuild" else 0
            nav_created = _materialize_generated_annotations(pdf, ir) if mode != "metadata" else 0
            if mode == "rebuild":
                report = _rebuild(pdf, ir, ctx, params)
            elif mode == "metadata":
                report = {"mode": "metadata", "note": "document-level fixes only; content and structure untouched"}
            else:
                report = _preserve(pdf, ir, params)
            se_lookup = report.pop("_se_obj", None)
            if dead_removed:
                report["dead_links_removed"] = dead_removed
            if mode != "metadata":
                report["toc_links_retargeted"] = _retarget_toc_links(pdf, ir)
            if nav_created or report.get("toc_links_retargeted"):
                if nav_created:
                    report["navigation_links_written"] = nav_created
                report["structure_destinations"] = _structure_destinations(pdf, ir, se_lookup)
            if se_lookup is not None:
                report["refs_set"] = _set_refs(ir, se_lookup)
                el_by_objgen = {se.objgen: ir.elements[eid] for eid, se in se_lookup.items() if eid in ir.elements}
            else:
                el_by_objgen = {e.existing_objgen: e for e in ir.elements.values() if e.existing_objgen}
            if params.footnotes and mode == "preserve":
                from pdfa11y.adapters.writer import footnotes
                footnotes.apply(pdf, ir, report, el_by_objgen, source_pdf=Path(ctx.working_pdf))
            if params.ua_fixups and mode != "metadata":
                from pdfa11y.adapters.writer import ua_fixups
                ua_fixups.apply(pdf, ir, report, el_by_objgen, pdfa_part=_pdfa_part(pdf), source_pdf=Path(ctx.working_pdf))
            _document_level(pdf, ir, params, report)
            if mode != "metadata":
                report["outline_structure_destinations"] = _outline_structure_destinations(pdf, ir, se_lookup)
            from pdfa11y.adapters.writer import ua2
            report["pdfua_target"] = ua2.target(ir, params.target)
            ir.stage_state["pdfua.target"] = report["pdfua_target"]
            if mode != "metadata" and report["pdfua_target"] == "pdfua2":
                ua2.apply(pdf, ir, report, se_lookup or {})
            _check_content_state(pdf, ir, report)
            pdf.save(out_path, fix_metadata_version=True, object_stream_mode=pikepdf.ObjectStreamMode.generate,
                     min_version="2.0" if report["pdfua_target"] == "pdfua2" else "")
        ctx.output_pdf = out_path
        artifacts = {"output_pdf": out_path}
        if params.write_mapping_report:
            mp = ctx.path("write_mapping.json")
            mp.write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8")
            artifacts["write_mapping"] = mp
        status = StageStatus.OK
        if report.get("unsplittable_conflicts") or report.get("default_artifact_text_ops") or \
                report.get("marked_content_state_errors"):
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
    # form XObjects keep their keys into the discarded ParentTree otherwise; the new ParentTree reuses those
    # numbers for pages and annotations (stale key 58 of a nested form pointed to a Link element). Their
    # MCIDs are removed by ua_fixups._strip_orphan_form_mcids.
    for o in pdf.objects:
        if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == pikepdf.Name.Form and "/StructParents" in o:
            del o["/StructParents"]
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
        res = tag_page(ops, text_claims.get(pi, {}), unit_claims.get(pi, {}), cmap, strip_existing=True,
                       color_overrides=_color_overrides(ir, pi, ops, totals))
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
                    desc = (a.contents if a.nav_kind == "footnote_existing" and a.contents else None) \
                        or el.alt or el.text.strip() or a.uri or a.dest or a.subtype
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
    report["_se_obj"] = se_obj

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


def _check_content_state(pdf: pikepdf.Pdf, ir: DocumentIR, report: dict) -> None:
    """Every written page: no marked content inside path objects, balanced BDC/EMC (PAC aborts on such streams)."""
    from pdfa11y.adapters.writer.content_tagger import marked_content_state_errors
    bad = {}
    for pi, page in enumerate(pdf.pages):
        try:
            errs = marked_content_state_errors(list(pikepdf.parse_content_stream(page)))
        except Exception:  # noqa: BLE001 - unparsable stream: reported by the validators
            continue
        if errs:
            bad[pi] = errs
            ir.add_issue("write.marked_content_state", f"page {pi + 1}: {'; '.join(errs[:3])}", Severity.ERROR,
                         stage="write", page=pi, requirement_ids=["PER-06"])
    report["marked_content_state_errors"] = sum(len(v) for v in bad.values())


def _set_refs(ir: DocumentIR, se_lookup: dict) -> int:
    """/Ref from the IR attribute ``ref_ids`` (D55: footnote mark Link <-> Note, PDF/UA-2 8.2.5.14)."""
    n = 0
    for eid, se in se_lookup.items():
        el = ir.elements.get(eid)
        targets = [se_lookup[r] for r in (el.attributes.get("ref_ids") or []) if r in se_lookup] if el else []
        if targets:
            se.Ref = pikepdf.Array(targets)
            n += 1
    return n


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
    if el.role in (Role.FIGURE, Role.FORMULA) and params.figure_bbox and el.bbox is not None and el.pages:
        bb = _to_user_space(el.bbox, ir.pages[el.pages[0]])
        attrs.append(pikepdf.Dictionary(O=pikepdf.Name.Layout, BBox=pikepdf.Array([round(v, 2) for v in bb]),
                                        Placement=pikepdf.Name.Block))
    deco = el.attributes.get("TextDecorationType")
    if deco in ("LineThrough", "Underline", "Overline"):  # D74: struck-out text (ISO 32000-1 14.8.5.4.3)
        attrs.append(pikepdf.Dictionary(O=pikepdf.Name.Layout, TextDecorationType=pikepdf.Name("/" + deco)))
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


def _has_layout_bbox(obj: pikepdf.Object) -> bool:
    a = obj.get("/A")
    items = list(a) if isinstance(a, pikepdf.Array) else [a] if a is not None else []
    return any(isinstance(x, pikepdf.Dictionary) and "/BBox" in x for x in items)


def _content_bbox(el: Element, ir: DocumentIR):
    """Union of the graphics and spans an element owns on its first page (elements read from existing tags
    carry no bbox of their own)."""
    from pdfa11y.ir.models import BBox
    page = ir.pages[el.pages[0]]
    graphics = {g.id: g for g in page.graphics}
    spans = {s.id: s for s in page.spans}
    boxes = [graphics[r.ref_id].bbox for r in el.content if r.kind == "graphic" and r.ref_id in graphics] + \
            [spans[r.ref_id].bbox for r in el.content if r.kind == "span" and r.ref_id in spans]
    return BBox.union_all(boxes) if boxes else None


def _add_layout_bbox(obj: pikepdf.Object, el: Element, ir: DocumentIR) -> bool:
    """Existing Figure/Formula without a Layout BBox (preserve mode): add one from the grounded content box.
    ISO 32000-1 14.8.5.4.3 requires it only across pages, but PAC checks every Figure and reflow/magnifiers use it."""
    role = str(obj.get("/S", "")).lstrip("/")
    if el.role not in (Role.FIGURE, Role.FORMULA) and role not in ("Figure", "Formula"):
        return False
    if not el.pages or _has_layout_bbox(obj):
        return False
    box = el.bbox or _content_bbox(el, ir)
    if box is None:
        return False
    bb = _to_user_space(box, ir.pages[el.pages[0]])
    layout = pikepdf.Dictionary(O=pikepdf.Name.Layout, BBox=pikepdf.Array([round(v, 2) for v in bb]),
                                Placement=pikepdf.Name.Block)
    a = obj.get("/A")
    if a is None:
        obj.A = layout
    elif isinstance(a, pikepdf.Array):
        a.append(layout)
    else:
        obj.A = pikepdf.Array([a, layout])
    return True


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
                if el.role == Role.TH and "/A" not in obj:
                    obj.A = pikepdf.Dictionary(O=pikepdf.Name.Table, Scope=pikepdf.Name.Column)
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
        if params.figure_bbox and _add_layout_bbox(obj, el, ir):
            changes["figure_bbox_added"] += 1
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


def _document_se(root):
    """The single top-level element (normally Document); the StructTreeRoot only if there is none."""
    k = root.get("/K")
    kids = list(k) if isinstance(k, pikepdf.Array) else [k] if k is not None else []
    ses = [x for x in kids if isinstance(x, pikepdf.Dictionary) and "/S" in x]
    docs = [x for x in ses if x.get("/S") == pikepdf.Name.Document]
    return docs[0] if len(docs) == 1 else ses[0] if len(ses) == 1 else root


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
            parent = pdf.get_object(owners.pop()) if len(owners) == 1 else _document_se(root)
            is_link = a.get("/Subtype") == pikepdf.Name.Link
            role = pikepdf.Name.Link if is_link else (pikepdf.Name.Form if a.get("/Subtype") == pikepdf.Name.Widget else pikepdf.Name.Annot)
            if is_link and parent.get("/S") == pikepdf.Name.TOCI:
                # ISO 32005: TOCI may not contain Link directly -> TOCI > Reference > Link
                ref_se = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructElem, S=pikepdf.Name.Reference,
                                                              P=parent, Pg=page.obj))
                pk = parent.get("/K")
                if isinstance(pk, pikepdf.Array):
                    pk.append(ref_se)
                elif pk is not None:
                    parent.K = pikepdf.Array([pk, ref_se])
                else:
                    parent.K = ref_se
                parent = ref_se
                changes["toci_reference_wrappers"] += 1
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


def _remove_dead_links(pdf: pikepdf.Pdf, ir: DocumentIR) -> int:
    """D67: drop the link annotations the navigation stage marked as removed (destination not in this document). The
    page's /Annots keeps its other entries in order; annot_index of the remaining IR annotations is updated."""
    n = 0
    for ir_page in ir.pages:
        gone = {a.annot_index for a in ir_page.annotations if a.removed and not a.generated and a.annot_index >= 0}
        if not gone:
            continue
        page = pdf.pages[ir_page.index]
        annots = page.obj.get("/Annots")
        if not isinstance(annots, pikepdf.Array):
            continue
        keep = pikepdf.Array([x for k, x in enumerate(annots) if k not in gone])
        page.obj.Annots = pdf.make_indirect(keep) if annots.is_indirect else keep
        shift = {}
        new_idx = 0
        for k in range(len(annots)):
            if k in gone:
                continue
            shift[k] = new_idx
            new_idx += 1
        for a in ir_page.annotations:
            if a.annot_index in shift and not a.removed:
                a.annot_index = shift[a.annot_index]
        ir_page.annotations = [a for a in ir_page.annotations if not a.removed]
        n += len(gone)
    return n


def _materialize_generated_annotations(pdf: pikepdf.Pdf, ir: DocumentIR) -> int:
    """Create the navigation Link annotations proposed in the IR (adapter ``navigation_links``).

    Invisible by construction: ``/Border [0 0 0]``, no appearance stream, no highlight change -
    the rendered page content is unchanged (verified by the integrity check of the evaluator).
    """
    n = 0
    for ir_page in ir.pages:
        gen = [a for a in ir_page.annotations if a.generated and a.objgen is None]
        if not gen:
            continue
        page = pdf.pages[ir_page.index]
        if page.obj.get("/Annots") is None:
            page.obj.Annots = pdf.make_indirect(pikepdf.Array())
        annots = page.obj.Annots
        for a in gen:
            r = a.rect_user
            if r is None:
                continue
            d = pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link,
                                   Rect=pikepdf.Array([round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)]),
                                   Border=pikepdf.Array([0, 0, 0]), F=4, P=page.obj,
                                   Contents=pikepdf.String((a.contents or "")[:500]))
            if a.uri:
                d.A = pikepdf.Dictionary(S=pikepdf.Name.URI, URI=pikepdf.String(a.uri))
            elif a.target_page is not None:
                x, y = a.target_xy or (None, None)
                dest = pikepdf.Array([pdf.pages[a.target_page].obj, pikepdf.Name.XYZ,
                                      x if x is not None else None, y if y is not None else None, None])
                d.A = pikepdf.Dictionary(S=pikepdf.Name.GoTo, D=dest)
            else:
                continue
            obj = pdf.make_indirect(d)
            annots.append(obj)
            a.annot_index = len(annots) - 1
            a.objgen = obj.objgen
            n += 1
    return n


# An existing TOC link is accepted when its destination is on the heading's page and its top lies between 2 pt below
# and 36 pt above the heading's top edge (own rule; PAC 2024 warns outside an unpublished tolerance and for
# whole-page destinations). Generated links point 6 pt above the heading (navigation.target_point).
TOC_DEST_BELOW_PT = 2.0
TOC_DEST_ABOVE_PT = 36.0
TARGET_POINT_OFFSET_PT = 6.0


def _resolve_dest(pdf: pikepdf.Pdf, d):
    """Explicit destination array of a /Dest or GoTo /D value (named destinations via /Dests or the name tree)."""
    if isinstance(d, (pikepdf.String, pikepdf.Name)):
        key = str(d).lstrip("/") if isinstance(d, pikepdf.Name) else str(d)
        found = None
        dests = pdf.Root.get("/Dests")
        if isinstance(dests, pikepdf.Dictionary):
            found = dests.get("/" + key)
        names = pdf.Root.get("/Names")
        if found is None and isinstance(names, pikepdf.Dictionary) and names.get("/Dests") is not None:
            try:
                found = pikepdf.NameTree(names.Dests).get(key)
            except Exception:
                found = None
        d = found.get("/D") if isinstance(found, pikepdf.Dictionary) else found
    return d if isinstance(d, pikepdf.Array) and len(d) >= 2 else None


def _dest_page_top(pdf: pikepdf.Pdf, d: pikepdf.Array) -> tuple[Optional[int], Optional[float]]:
    page_idx = {p.objgen: i for i, p in enumerate(pdf.pages)}
    pg = page_idx.get(d[0].objgen) if d[0].is_indirect else (int(d[0]) if isinstance(d[0], int) else None)
    kind = str(d[1])
    top = None
    try:
        if kind == "/XYZ" and len(d) > 3 and d[3] is not None:
            top = float(d[3])
        elif kind in ("/FitH", "/FitBH") and len(d) > 2 and d[2] is not None:
            top = float(d[2])
        elif kind == "/FitR" and len(d) > 5:
            top = float(d[5])
    except (TypeError, ValueError):
        top = None
    return pg, top  # top None: the destination is the whole page (/Fit, /FitB, /XYZ without top)


def _color_overrides(ir: DocumentIR, pi: int, ops: list, totals: dict) -> dict:
    """D34: op_index -> (set, restore) colour operators for spans with ``fill_override``.

    Skipped for pages that use colour-space operators (cs/sc/scn): restoring with a device operator would change the
    current colour space for the operators after it."""
    spans = [s for s in ir.pages[pi].spans if s.fill_override and s.color]
    if not spans:
        return {}
    if any(str(op.operator) in ("cs", "sc", "scn") for op in ops):
        totals["contrast_pages_skipped_colorspace"] = totals.get("contrast_pages_skipped_colorspace", 0) + 1
        return {}
    out: dict = {}
    for s in spans:
        if s.op_index in out:
            continue
        new = [float(x) for x in s.fill_override.split(",")]
        old = [float(x) for x in s.color.split(",")]
        restore_op = {1: "g", 3: "rg", 4: "k"}.get(len(old))
        if restore_op is None or len(new) != 3:
            continue
        out[s.op_index] = ([pikepdf.ContentStreamInstruction(new, pikepdf.Operator("rg"))],
                           [pikepdf.ContentStreamInstruction(old, pikepdf.Operator(restore_op))])
    totals["contrast_text_ops_recolored"] = totals.get("contrast_text_ops_recolored", 0) + len(out)
    return out


def _revert_unconfirmed_candidates(ir: DocumentIR) -> None:
    """Safety net: a vector logo candidate (rule_based) that no VLM confirmed (step skipped, failed, over budget) is
    written as the artifact it was before candidates existed."""
    from pdfa11y.adapters.ai.stage_adapters import is_vector_logo_candidate, revert_candidate
    for el in list(ir.elements.values()):
        if is_vector_logo_candidate(el) and not (el.alt and el.attributes.get("alt_source") == "genai"):
            revert_candidate(ir, el, "no VLM confirmation before writing")


# D63: existing footnote-mark links are checked as well; D67: existing figure/table/section links whose destination
# is not in this document
EXISTING_NAV = ("toc_existing", "footnote_existing", "ref_existing")


def _retarget_toc_links(pdf: pikepdf.Pdf, ir: DocumentIR) -> int:
    """Correct existing TOC links whose destination misses the heading of their entry (see TOC_DEST_*), and (D63)
    existing footnote-mark links whose destination misses their Note (e.g. a named destination of the full book
    that this excerpt does not contain)."""
    n = 0
    for ir_page in ir.pages:
        for a in ir_page.annotations:
            if a.generated or a.nav_kind not in EXISTING_NAV or a.objgen is None or a.target_page is None:
                continue
            try:
                obj = pdf.get_object(a.objgen)
            except Exception:
                continue
            act = obj.get("/A")
            raw = obj.get("/Dest") if act is None else (act.get("/D") if act.get("/S") == pikepdf.Name.GoTo else None)
            if raw is None and act is not None:
                continue  # not a GoTo link (e.g. URI, JavaScript): left alone
            d = _resolve_dest(pdf, raw) if raw is not None else None
            pg, top = _dest_page_top(pdf, d) if d is not None else (None, None)
            x, y = a.target_xy or (None, None)
            head_top = y - TARGET_POINT_OFFSET_PT if y is not None else None
            ok = (pg == a.target_page and top is not None and head_top is not None
                  and head_top - TOC_DEST_BELOW_PT <= top <= head_top + TOC_DEST_ABOVE_PT)
            if ok:
                continue
            new = pikepdf.Array([pdf.pages[a.target_page].obj, pikepdf.Name.XYZ, x, y, None])
            obj.A = pikepdf.Dictionary(S=pikepdf.Name.GoTo, D=new)
            if "/Dest" in obj:
                del obj["/Dest"]
            n += 1
            ir.add_decision(stage="write", rule={"toc_existing": "writer.toc_link.retarget",
                                                 "footnote_existing": "writer.footnote_link.retarget"}.get(
                                a.nav_kind, "writer.reference_link.retarget"), outcome="corrected",
                            reason="TOC link did not lead to its heading (other page, whole page or outside "
                                   f"-{TOC_DEST_BELOW_PT:g}/+{TOC_DEST_ABOVE_PT:g} pt of the heading's top)",
                            features={"annotation": a.id, "heading": a.target_element_id, "old_page": None if pg is None else pg + 1,
                                      "old_top": top, "new_page": a.target_page + 1, "new_top": y,
                                      "named": isinstance(raw, (pikepdf.String, pikepdf.Name))})
    return n


def _structure_destinations(pdf: pikepdf.Pdf, ir: DocumentIR, se_lookup: Optional[dict]) -> int:
    """Add a structure destination (/SD, ISO 32000-2 12.3.2.3) next to the page destination (generated links and
    TOC links whose destination was corrected)."""
    n = 0
    for ir_page in ir.pages:
        for a in ir_page.annotations:
            if not (a.objgen and a.target_element_id and (a.generated or a.nav_kind in EXISTING_NAV)):
                continue
            t = ir.elements.get(a.target_element_id)
            se = None
            if se_lookup is not None:
                se = se_lookup.get(a.target_element_id)
            elif t is not None and t.existing_objgen:
                try:
                    se = pdf.get_object(t.existing_objgen)
                except Exception:
                    se = None
            if se is None:
                continue
            act = pdf.get_object(a.objgen).get("/A")
            if act is not None and act.get("/S") == pikepdf.Name.GoTo:
                d = _resolve_dest(pdf, act.get("/D"))  # existing links may use a named destination
                if d is None:
                    continue
                left = d[2] if str(d[1]) == "/XYZ" and len(d) > 2 else None
                top = _dest_page_top(pdf, d)[1]
                act.SD = pikepdf.Array([se, pikepdf.Name.XYZ, left, top, None])
                n += 1
    return n


def _outline_structure_destinations(pdf: pikepdf.Pdf, ir: DocumentIR, se_lookup: Optional[dict]) -> int:
    """Give bookmarks a structure destination (PDF/UA-2 8.8) when the title uniquely names a heading.

    Applies to generated and existing outline items; the page destination is kept for older viewers.
    """
    import re as _re
    import unicodedata as _ud
    outlines = pdf.Root.get("/Outlines")
    if outlines is None or outlines.get("/First") is None:
        return 0

    def norm(t: str) -> str:
        t = _ud.normalize("NFKC", t or "").lower()
        return _re.sub(r"[^\w]+", " ", t).strip()

    heads: dict[str, list] = {}
    for e in ir.elements.values():
        if e.role.heading_level and e.text.strip() and e.pages:
            heads.setdefault(norm(e.text), []).append(e)
    page_idx = {p.objgen: i for i, p in enumerate(pdf.pages)}
    n = 0
    stack = [outlines.First]
    seen: set = set()
    while stack:
        it = stack.pop()
        if not isinstance(it, pikepdf.Dictionary) or it.objgen in seen:
            continue
        seen.add(it.objgen)
        if it.get("/Next") is not None:
            stack.append(it.Next)
        if it.get("/First") is not None:
            stack.append(it.First)
        act = it.get("/A")
        dest = it.get("/Dest") if act is None else (act.get("/D") if act.get("/S") == pikepdf.Name.GoTo else None)
        if not isinstance(dest, pikepdf.Array) or len(dest) < 2 or (act is not None and "/SD" in act):
            continue
        cands = heads.get(norm(pdf_text(it.get("/Title"))), [])
        if len(cands) != 1:
            continue
        h = cands[0]
        if dest[0].is_indirect and page_idx.get(dest[0].objgen) not in (None, h.pages[0]):
            continue
        se = se_lookup.get(h.id) if se_lookup is not None else None
        if se is None and h.existing_objgen:
            try:
                se = pdf.get_object(h.existing_objgen)
            except Exception:
                se = None
        if se is None:
            continue
        sd = pikepdf.Array([se, *list(dest)[1:]])
        it.A = pikepdf.Dictionary(S=pikepdf.Name.GoTo, D=dest, SD=sd)
        if "/Dest" in it:
            del it["/Dest"]
        n += 1
    return n


_TABS_PDF17 = {"/R", "/C", "/S"}
_TABS_PDF20 = _TABS_PDF17 | {"/A", "/W"}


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
        # /S on every page with annotations (PDF/UA-1 7.18.3); also on pages whose /Tabs value does not exist in the
        # file's PDF version (/A, /W are PDF 2.0 values; InDesign writes /W into 1.7 files). Such a value is the
        # suspected cause of PAC aborting with "The given key was not present in the dictionary" (D36)
        valid = _TABS_PDF20 if str(pdf.pdf_version) >= "2.0" else _TABS_PDF17
        fixed = 0
        for page in pdf.pages:
            tabs = page.obj.get("/Tabs")
            if page.obj.get("/Annots") or (tabs is not None and str(tabs) not in valid):
                if tabs is not None and str(tabs) not in valid:
                    fixed += 1
                page.obj.Tabs = pikepdf.Name.S
        if fixed:
            report["tabs_invalid_for_version_fixed"] = fixed
    with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as meta:
        if md.title:
            meta["dc:title"] = md.title
        if md.lang:
            meta["dc:language"] = [md.lang]
        # never write pdfuaid here: conformance identification is evidence-gated (conformance_gate)
        if "pdfuaid:part" in meta and not ir.stage_state.get("conformance.claim_allowed"):
            del meta["pdfuaid:part"]
            if "pdfuaid:rev" in meta:
                del meta["pdfuaid:rev"]
            report["removed_unverified_pdfua_claim"] = True
    if md.title:
        pdf.docinfo["/Title"] = pikepdf.String(md.title)
    report["title"] = md.title
    report["lang"] = md.lang
    if params.generate_bookmarks:
        report["bookmarks_added"] = _bookmarks(pdf, ir)
    if params.drop_cidsets:
        _drop_cidsets(pdf, ir, report)


def _pdfa_part(pdf: pikepdf.Pdf) -> str:
    try:
        with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as meta:
            return str(meta.get("pdfaid:part") or "")
    except Exception:  # unreadable XMP: be conservative only about PDF/A-1
        return ""


def _drop_cidsets(pdf: pikepdf.Pdf, ir: DocumentIR, report: dict) -> None:
    """Remove /CIDSet from CID font descriptors.

    CIDSet is optional in ISO 32000-1/-2 and has no effect on rendering or text extraction. Word/Office exports
    frequently write a CIDSet that does not list every glyph of the embedded subset, which violates PDF/UA-1
    7.21.4.2 (veraPDF rule 7.21.4.2-2) and blocks the evidence-gated PDF/UA identification. Removing it is the
    standard lossless fix. Exception: PDF/A-1 *requires* CIDSet for subset CID fonts, so a file that declares
    PDF/A-1 keeps it and the issue is reported instead.
    """
    pdfa_part = _pdfa_part(pdf)
    descriptors = [o for o in pdf.objects
                   if isinstance(o, pikepdf.Dictionary) and o.get("/Type") == "/FontDescriptor" and "/CIDSet" in o]
    if not descriptors:
        return
    names = [str(o.get("/FontName", "?")) for o in descriptors]
    if pdfa_part == "1":
        ir.add_issue("write.cidset_kept_pdfa1",
                     f"CIDSet kept in {len(names)} font(s) because the file declares PDF/A-1 (CIDSet required there); "
                     "PDF/UA-1 7.21.4.2 may fail if it is incomplete", Severity.WARNING, stage="write",
                     requirement_ids=["ROB-05"])
        report["cidsets_kept_pdfa1"] = len(names)
        return
    for o in descriptors:
        del o["/CIDSet"]
    report["cidsets_removed"] = len(names)
    ir.add_decision(stage="write", rule="writer.font.drop_cidset", outcome="removed",
                    reason="CIDSet is optional and often incomplete in Office exports (PDF/UA-1 7.21.4.2); "
                           "removal does not change rendering or text",
                    features={"fonts": names, "pdfaid_part": pdfa_part or None})


OUTLINE_TITLE_TOKEN_SHARE = 0.6  # a bookmark is grounded if this share of its title words is on its target page (±1)
OUTLINE_MIN_GROUNDED = 0.5  # an existing outline is kept if at least this share of its resolvable items is grounded
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _outline_items(pdf: pikepdf.Pdf) -> list[tuple[str, Optional[int]]]:
    """(title, target page index or None) for every outline item, depth first."""
    pages = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
    named: dict[str, Any] = {}
    try:
        if "/Names" in pdf.Root and "/Dests" in pdf.Root.Names:
            named = {str(k): v for k, v in pikepdf.NameTree(pdf.Root.Names.Dests).items()}
        elif "/Dests" in pdf.Root:
            named = {str(k).lstrip("/"): v for k, v in pdf.Root.Dests.items()}
    except Exception:  # damaged name tree: targets stay unknown
        named = {}

    def page_of(d: Any) -> Optional[int]:
        if isinstance(d, (pikepdf.String, pikepdf.Name)):
            d = named.get(str(d).lstrip("/") if isinstance(d, pikepdf.Name) else str(d))
        if isinstance(d, pikepdf.Dictionary):
            d = d.get("/D")
        if isinstance(d, pikepdf.Array) and len(d):
            if isinstance(d[0], pikepdf.Dictionary):
                return pages.get(d[0].objgen)
            try:
                return int(d[0])
            except (TypeError, ValueError):
                return None
        return None

    out: list[tuple[str, Optional[int]]] = []
    seen: set = set()

    def walk(node: Any) -> None:
        it = node.get("/First")
        while isinstance(it, pikepdf.Dictionary) and len(out) < 5000:
            if it.is_indirect:
                if it.objgen in seen:
                    return
                seen.add(it.objgen)
            d = it.get("/Dest")
            if d is None and isinstance(it.get("/A"), pikepdf.Dictionary) and it.A.get("/S") == pikepdf.Name.GoTo:
                d = it.A.get("/D")
            out.append((pdf_text(it.get("/Title")), page_of(d)))
            if "/First" in it:
                walk(it)
            it = it.get("/Next")
    walk(pdf.Root.Outlines)
    return out


def outline_grounding(items: list[tuple[str, Optional[int]]], page_texts: list[str]) -> tuple[int, int]:
    """(grounded, resolvable): items whose title words are mostly on the target page or its neighbours (D38).

    File-name bookmarks from merging PDFs ("Inhalt16", "2025-03-05-Digitalisierungsleitlinie", "Oktober
    2026_01.pdf") are not on their pages; author bookmarks, even when worded differently from the heading, mostly are.
    """
    toks = [{t.lower() for t in _TOKEN_RE.findall(t)} for t in page_texts]
    grounded = known = 0
    for title, pg in items:
        words = [t.lower() for t in _TOKEN_RE.findall(title)]
        if not words or pg is None or not 0 <= pg < len(toks):
            continue
        known += 1
        near = set().union(*toks[max(0, pg - 1):pg + 2])
        if sum(w in near for w in words) / len(words) >= OUTLINE_TITLE_TOKEN_SHARE:
            grounded += 1
    return grounded, known


def _bookmarks(pdf: pikepdf.Pdf, ir: DocumentIR) -> int:
    """Create an outline from headings when the document has none, or when its outline is not grounded in the
    pages it points to (file-name bookmarks of merged PDFs; navigation aid, OPE-05, D38)."""
    heads = [(e.heading_level or e.role.heading_level, e) for e, _ in ir.walk()
             if e.role.heading_level and e.text.strip() and e.pages]
    if "/Outlines" in pdf.Root and pdf.Root.Outlines.get("/First") is not None:
        items = _outline_items(pdf)
        page_texts = [" ".join(l.text for l in p.lines) for p in ir.pages]
        grounded, known = outline_grounding(items, page_texts)
        if not heads or not known or grounded / known >= OUTLINE_MIN_GROUNDED:
            return 0
        ir.add_decision(stage="write", rule="writer.outline_replaced", outcome=f"{len(heads)} heading bookmarks",
                        reason=f"only {grounded} of {known} existing bookmarks are found on their target pages "
                               f"(< {OUTLINE_MIN_GROUNDED:.0%}); outline rebuilt from headings",
                        features={"old_titles": [t for t, _ in items][:30], "grounded": grounded, "resolvable": known})
        ir.add_issue("write.outline_replaced", f"{len(items)} bookmarks that do not match the document text (e.g. file "
                     f"names of merged PDFs) replaced by {len(heads)} bookmarks from headings", Severity.INFO,
                     stage="write", requirement_ids=["OPE-05"])
        del pdf.Root["/Outlines"]
    if not heads:
        return 0
    from pdfa11y.adapters.writer.outline_titles import bookmark_title, heading_spans
    n = 0
    spans = ir.span_index()
    repaired = []
    with pdf.open_outline() as outline:
        stack: list[tuple[int, Any]] = []
        for lvl, e in heads:
            title = bookmark_title(heading_spans(e, spans), e.text)
            if title != " ".join(e.text.split())[:200]:
                repaired.append({"element": e.id, "from": e.text.strip()[:80], "to": title[:80]})
            item = pikepdf.OutlineItem(title, e.pages[0])
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            (stack[-1][1].children if stack else outline.root).append(item)
            stack.append((lvl, item))
            n += 1
    if repaired:
        ir.add_decision(stage="write", rule="writer.bookmark_titles", outcome=f"{len(repaired)} of {n} titles repaired",
                        reason="bookmark title rebuilt from the heading's spans (stream order for interleaved runs, "
                               "duplicates and smaller text removed, letter spacing and hyphenation joined); the "
                               "structure tree is unchanged (D39)", features={"examples": repaired[:15]})
    return n
