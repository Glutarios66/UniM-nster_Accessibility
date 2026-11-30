from __future__ import annotations

import hashlib
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Optional

import pikepdf

from pdfa11y.adapters.layout.grounded import iter_page_primitives
from pdfa11y.ir.models import (
    Annotation, BBox, DocumentIR, Element, FontInfo, MetadataIR, PageIR, Role, Severity, SourceInfo, TaggingState,
)
from pdfa11y.pdfutil import STANDARD_ROLES, number_tree_items, pdf_text
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class ParseParams(AdapterParams):
    scanned_image_coverage: float = 0.5
    min_visible_chars: int = 10
    read_existing_structure: bool = True
    math_glyph_unicode: bool = True


class PikePDFParser(StageAdapter):
    name = "pikepdf_parser"
    stage = Stage.PARSE
    version = "1.2"
    description = "Parses metadata, fonts, annotations, page features, existing structure tree."
    Params = ParseParams

    def run(self, ir, ctx, params: ParseParams) -> StageResult:  # type: ignore[override]
        src = ctx.working_pdf
        math_fixes: list = []
        if params.math_glyph_unicode:
            try:
                from pdfa11y.adapters.parsing.math_glyphs import repair_file
                dst = ctx.path("working_fonts.pdf")
                math_fixes = repair_file(src, dst)
                if math_fixes:
                    ctx.working_pdf = src = dst
            except Exception as exc:  # noqa: BLE001
                math_fixes = [{"error": f"{type(exc).__name__}: {exc}"[:200]}]
        with pikepdf.open(src) as pdf:
            source_has_structure = "/StructTreeRoot" in pdf.Root
            sha = sha256_file(ctx.source_pdf)
            info = SourceInfo(
                filename=ctx.shared.get("source_filename", ctx.source_pdf.name),
                sha256=sha,
                size_bytes=ctx.source_pdf.stat().st_size,
                pdf_version=str(pdf.pdf_version),
                page_count=len(pdf.pages),
                encrypted=bool(pdf.is_encrypted),
                producer=pdf_text(pdf.docinfo.get("/Producer")) if pdf.docinfo is not None else None,
                creator=pdf_text(pdf.docinfo.get("/Creator")) if pdf.docinfo is not None else None,
            )
            doc = DocumentIR(ir_id=f"ir-{uuid.uuid4().hex[:12]}", source=info)
            doc.metadata = _read_metadata(pdf)
            doc.fonts = _read_fonts(pdf)
            page_index = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
            for i, page in enumerate(pdf.pages):
                doc.pages.append(_read_page(page, i))
            _check_destinations(pdf, doc, page_index)
            doc.tagging = TaggingState()
            if params.read_existing_structure:
                _read_structure(pdf, doc, page_index)

        # grounded pass for page features (text vs. image evidence, existing MCIDs)
        content_mcids: dict[int, set[int]] = {}
        untagged_text: dict[int, int] = {}
        for prims in iter_page_primitives(src):
            page = doc.pages[prims.index]
            visible = [g for g in prims.glyphs if g.render_mode != 3 and g.text.strip()]
            invisible = [g for g in prims.glyphs if g.render_mode == 3 and g.text.strip()]
            area = max(prims.width * prims.height, 1.0)
            img_area = 0.0
            for g in prims.graphics:
                if g.kind in ("image", "inline_image") or (g.kind == "form" and g.width):
                    x0, y0, x1, y1 = g.bbox
                    w = max(0.0, min(x1, prims.width) - max(x0, 0.0))
                    h = max(0.0, min(y1, prims.height) - max(y0, 0.0))
                    img_area += w * h
            f = page.features
            f.text_op_count = sum(1 for o in prims.operators if o in ("Tj", "TJ", "'", '"'))
            f.char_count = len(visible)
            f.invisible_text_chars = len(invisible)
            f.unmapped_unicode_chars = sum(1 for g in prims.glyphs if g.text.startswith("(cid:"))
            f.image_count = sum(1 for g in prims.graphics if g.kind in ("image", "inline_image"))
            f.image_coverage = round(min(1.0, img_area / area), 4)
            f.path_count = sum(1 for g in prims.graphics if g.kind == "path")
            f.has_existing_mcids = any(g.existing_mcid is not None for g in prims.glyphs)
            f.is_scanned = f.image_coverage >= params.scanned_image_coverage and f.char_count < params.min_visible_chars
            f.needs_ocr = f.is_scanned and f.invisible_text_chars < params.min_visible_chars
            if f.is_scanned and f.invisible_text_chars >= params.min_visible_chars:
                from pdfa11y.adapters.ocr.quality import corrupt_text_ratio
                bad, ratio = corrupt_text_ratio(g.text for g in invisible)
                if bad >= 3 and ratio >= 0.2:
                    safe = (not source_has_structure and not doc.tagging.has_struct_tree
                            and not doc.tagging.marked and not page.rotation
                            and all(g.render_mode == 3 and not g.in_form and g.existing_mcid is None
                                    for g in prims.glyphs))
                    doc.add_issue("parse.ocr_layer_suspect", "Existing OCR has corrupt character encoding; " +
                                  ("scheduled for replacement" if safe else "manual review required"),
                                  Severity.WARNING, stage="parse", page=prims.index)
                    doc.add_decision(stage="parse", rule="ocr.existing_encoding", outcome="retry" if safe else "review",
                                     reason="at least three corrupt glyphs and at least 20% corrupt encoding",
                                     features={"page": prims.index, "bad_glyphs": bad, "bad_ratio": round(ratio, 4)})
                    if safe:
                        f.needs_ocr = True
                        doc.stage_state.setdefault("ocr.replace_ops", {})[str(prims.index)] = sorted(
                            {g.op_index for g in prims.glyphs})
            page.content_op_count = prims.op_count
            page.content_digest = prims.content_digest
            untagged_text[prims.index] = sum(1 for g in visible if g.existing_mcid is None and not g.in_artifact)
            content_mcids[prims.index] = {g.existing_mcid for g in prims.glyphs if g.existing_mcid is not None} | {
                g.existing_mcid for g in prims.graphics if g.existing_mcid is not None}
            for w in prims.warnings[:20]:
                doc.add_issue("parse.content_warning", w, Severity.INFO, stage="parse", page=prims.index)

        doc.stage_state["parse.untagged_text_glyphs"] = sum(untagged_text.values())
        _check_parent_tree(doc, content_mcids)
        _profile(doc)
        n_scanned = doc.profile.scanned_pages
        summary = (f"{info.page_count} pages, PDF {info.pdf_version}, tagged={doc.tagging.has_struct_tree}, "
                   f"scanned_pages={n_scanned}, category={doc.profile.category}")
        status = StageStatus.OK
        fixed = [r for r in math_fixes if "code" in r]
        if fixed:
            doc.source.working_pdf_note = "ToUnicode of TeX math fonts corrected by glyph shape (D75)"
            doc.add_decision(stage="parse", rule="parse.math_glyph_unicode", outcome="corrected",
                             reason=f"{len(fixed)} glyph codes of TeX math fonts mapped by their shape (Latin Modern "
                                    "Math reference): " + ", ".join(f"/{r['glyph']} {r['old']!r}->{r['new']!r} "
                                                                     f"({r['score']})" for r in fixed[:12]),
                             features={"fonts": sorted({r["font"] for r in fixed})})
            summary += f", math_glyphs_corrected={len(fixed)}"
        elif math_fixes:
            doc.add_issue("parse.math_glyph_unicode_failed", math_fixes[0].get("error", ""), Severity.INFO,
                          stage="parse")
        if info.encrypted:
            doc.add_issue("parse.encrypted", "Document is encrypted; output may require the same permissions.",
                          Severity.WARNING, stage="parse")
        return StageResult(ir=doc, status=status, summary=summary,
                           counts={"pages": info.page_count, "fonts": len(doc.fonts),
                                   "existing_struct_elems": doc.tagging.struct_elem_count})


def _read_metadata(pdf: pikepdf.Pdf) -> MetadataIR:
    md = MetadataIR()
    di = pdf.docinfo if pdf.docinfo is not None else {}
    md.title = pdf_text(di.get("/Title")) or None
    if md.title:
        md.title_source = "docinfo"
    md.author = pdf_text(di.get("/Author")) or None
    md.subject = pdf_text(di.get("/Subject")) or None
    md.keywords = pdf_text(di.get("/Keywords")) or None
    lang = pdf.Root.get("/Lang")
    if lang is not None:
        md.lang = pdf_text(lang) or None
        md.lang_source = "catalog"
    try:
        meta = pdf.open_metadata()
        md.has_xmp = "/Metadata" in pdf.Root
        t = meta.get("dc:title")
        md.xmp_title = str(t) if t else None
        part = meta.get("pdfuaid:part")
        md.pdfua_part = str(part) if part else None
    except Exception:
        md.has_xmp = "/Metadata" in pdf.Root
    vp = pdf.Root.get("/ViewerPreferences")
    if vp is not None and "/DisplayDocTitle" in vp:
        md.display_doc_title = bool(vp.DisplayDocTitle)
    md.has_outlines = "/Outlines" in pdf.Root and bool(pdf.Root.Outlines.get("/First"))
    return md


def _read_fonts(pdf: pikepdf.Pdf) -> list[FontInfo]:
    fonts: dict[tuple, FontInfo] = {}

    def visit(res: Any, page_idx: int, depth: int = 0) -> None:
        if res is None or depth > 6:
            return
        fdict = res.get("/Font")
        if fdict is not None:
            for _, f in fdict.items():
                try:
                    key = f.objgen if f.is_indirect else (id(f),)
                    sub = str(f.get("/Subtype", ""))
                    name = str(f.get("/BaseFont", "?"))
                    desc = f.get("/FontDescriptor")
                    if sub == "/Type0":
                        df = f.DescendantFonts[0]
                        desc = df.get("/FontDescriptor")
                    embedded = sub == "/Type3" or (desc is not None and any(
                        k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3")))
                    fi = fonts.get(key)
                    if fi is None:
                        fi = FontInfo(name=name.lstrip("/"), subtype=sub.lstrip("/"), embedded=embedded,
                                      has_to_unicode="/ToUnicode" in f)
                        fonts[key] = fi
                    if page_idx not in fi.pages:
                        fi.pages.append(page_idx)
                except Exception:
                    continue
        xo = res.get("/XObject")
        if xo is not None:
            for _, x in xo.items():
                try:
                    if x.get("/Subtype") == pikepdf.Name.Form and "/Resources" in x:
                        visit(x.Resources, page_idx, depth + 1)
                except Exception:
                    continue

    for i, page in enumerate(pdf.pages):
        visit(page.obj.get("/Resources"), i)
    return list(fonts.values())


def _read_page(page: pikepdf.Page, i: int) -> PageIR:
    mb = tuple(float(v) for v in page.mediabox)
    cb_obj = page.obj.get("/CropBox")
    cb = tuple(float(v) for v in cb_obj) if cb_obj is not None else None
    rot = int(page.obj.get("/Rotate", 0)) % 360
    w, h = abs(mb[2] - mb[0]), abs(mb[3] - mb[1])
    if rot in (90, 270):
        w, h = h, w
    p = PageIR(index=i, width=w, height=h, rotation=rot, mediabox=mb, cropbox=cb, layout_rotation=rot)  # type: ignore[arg-type]
    sp = page.obj.get("/StructParents")
    p.existing_struct_parents = int(sp) if sp is not None else None
    tabs = page.obj.get("/Tabs")
    p.tabs = str(tabs).lstrip("/") if tabs is not None else None
    annots = page.obj.get("/Annots")
    if annots is not None:
        for k, a in enumerate(annots):
            try:
                sub = str(a.get("/Subtype", "")).lstrip("/")
                r = [float(v) for v in a.Rect]
                ub = BBox(x0=min(r[0], r[2]), y0=min(r[1], r[3]), x1=max(r[0], r[2]), y1=max(r[1], r[3]))
                rect = _to_page_space(ub, p)
                uri = dest = None
                act = a.get("/A")
                if act is not None and act.get("/S") == pikepdf.Name.URI:
                    uri = pdf_text(act.get("/URI"))
                elif act is not None and act.get("/S") == pikepdf.Name.GoTo:
                    dest = str(act.get("/D"))
                elif "/Dest" in a:
                    dest = str(a.Dest)
                p.annotations.append(Annotation(
                    id=f"p{i}-a{k}", page=i, subtype=sub, rect=rect, rect_user=ub,
                    objgen=a.objgen if a.is_indirect else None, annot_index=k, uri=uri, dest=dest,
                    contents=pdf_text(a.get("/Contents")) or None,
                    existing_struct_parent=int(a.StructParent) if "/StructParent" in a else None,
                ))
            except Exception as exc:
                p.annotations.append(Annotation(id=f"p{i}-a{k}", page=i, subtype="?", rect=BBox(x0=0, y0=0, x1=0, y1=0),
                                                annot_index=k, contents=f"unreadable annotation: {exc}"))
    return p


def _check_destinations(pdf: pikepdf.Pdf, doc, page_index: dict) -> None:
    dests = pdf.Root.get("/Dests")
    names = pdf.Root.get("/Names")
    tree = None
    if isinstance(names, pikepdf.Dictionary) and names.get("/Dests") is not None:
        try:
            tree = pikepdf.NameTree(names.Dests)
        except Exception:
            tree = None

    def resolve(d) -> Optional[bool]:
        if isinstance(d, (pikepdf.String, pikepdf.Name)):
            key = str(d).lstrip("/") if isinstance(d, pikepdf.Name) else str(d)
            found = dests.get("/" + key) if isinstance(dests, pikepdf.Dictionary) else None
            if found is None and tree is not None:
                try:
                    found = tree.get(key)
                except Exception:
                    found = None
            d = found.get("/D") if isinstance(found, pikepdf.Dictionary) else found
        if not isinstance(d, pikepdf.Array) or len(d) < 1:
            return False
        first = d[0]
        if isinstance(first, pikepdf.Dictionary) and first.is_indirect:
            return first.objgen in page_index
        return isinstance(first, int) and 0 <= int(first) < len(pdf.pages)

    for i, page in enumerate(pdf.pages):
        annots = page.obj.get("/Annots") or []
        for a_ir in doc.pages[i].annotations:
            if a_ir.subtype != "Link" or a_ir.uri or a_ir.annot_index >= len(annots):
                continue
            try:
                a = annots[a_ir.annot_index]
                act = a.get("/A")
                if isinstance(act, pikepdf.Dictionary) and act.get("/S") == pikepdf.Name.GoTo:
                    a_ir.dest_resolves = resolve(act.get("/D"))
                elif "/Dest" in a:
                    a_ir.dest_resolves = resolve(a.Dest)
            except Exception:
                a_ir.dest_resolves = None


def _to_page_space(b: BBox, p: PageIR) -> BBox:
    """Convert default user space rect into pdfminer page space (origin moved, rotation applied)."""
    x0m, y0m, x1m, y1m = p.mediabox
    pts = [(b.x0, b.y0), (b.x1, b.y1)]
    out = []
    for x, y in pts:
        if p.rotation == 90:
            out.append((y - y0m, x1m - x))
        elif p.rotation == 180:
            out.append((x1m - x, y1m - y))
        elif p.rotation == 270:
            out.append((y1m - y, x - x0m))
        else:
            out.append((x - x0m, y - y0m))
    xs, ys = [q[0] for q in out], [q[1] for q in out]
    return BBox(x0=min(xs), y0=min(ys), x1=max(xs), y1=max(ys))


def _read_structure(pdf: pikepdf.Pdf, doc: DocumentIR, page_index: dict) -> None:
    ts = doc.tagging
    mi = pdf.Root.get("/MarkInfo")
    ts.marked = bool(mi is not None and mi.get("/Marked", False))
    ts.suspects = bool(mi is not None and mi.get("/Suspects", False))
    root = pdf.Root.get("/StructTreeRoot")
    if root is None:
        return
    ts.has_struct_tree = True
    rm = root.get("/RoleMap")
    if rm is not None:
        ts.role_map = {str(k).lstrip("/"): str(v).lstrip("/") for k, v in rm.items()}
    roles: Counter[str] = Counter()
    counter = [0]
    mcid_total = [0]
    elements: dict[str, Element] = {}

    def resolve_role(s: str) -> str:
        seen = set()
        while s not in STANDARD_ROLES and s in ts.role_map and s not in seen:
            seen.add(s)
            s = ts.role_map[s]
        return s

    def walk(node: Any, parent_id: Optional[str], inherited_pg: Optional[int], depth: int) -> Optional[str]:
        if depth > 200:
            ts.problems.append("structure tree deeper than 200 levels")
            return None
        if not isinstance(node, pikepdf.Dictionary):
            return None
        s_raw = str(node.get("/S", "/NonStruct")).lstrip("/")
        role_std = resolve_role(s_raw)
        roles[s_raw] += 1
        pg = inherited_pg
        if "/Pg" in node:
            pg = page_index.get(node.Pg.objgen, inherited_pg)
        counter[0] += 1
        eid = f"orig-{counter[0]}"
        try:
            role = Role(role_std)
        except ValueError:
            role = Role.SPAN if role_std in ("NonStruct", "Private") else Role.DIV
            if role_std not in STANDARD_ROLES:
                ts.problems.append(f"non-standard role without RoleMap: {s_raw}")
        el = Element(id=eid, role=role, parent_id=parent_id, source_adapter="existing_structure",
                     alt=pdf_text(node.get("/Alt")) or None, actual_text=pdf_text(node.get("/ActualText")) or None,
                     lang=pdf_text(node.get("/Lang")) or None, title=pdf_text(node.get("/T")) or None,
                     existing_objgen=node.objgen if node.is_indirect else None,
                     attributes={"raw_role": s_raw, "mcids": [], "objrs": []})
        elements[eid] = el
        kids = node.get("/K")
        if kids is None:
            kids_list = []
        elif isinstance(kids, pikepdf.Array):
            kids_list = list(kids)
        else:
            kids_list = [kids]
        for k in kids_list:
            if isinstance(k, int) or (isinstance(k, pikepdf.Object) and k._type_code == pikepdf.ObjectType.integer):
                el.attributes["mcids"].append([pg, int(k)])
                mcid_total[0] += 1
            elif isinstance(k, pikepdf.Dictionary):
                t = k.get("/Type")
                if t == pikepdf.Name.MCR:
                    kpg = page_index.get(k.Pg.objgen, pg) if "/Pg" in k else pg
                    el.attributes["mcids"].append([kpg, int(k.MCID)])
                    mcid_total[0] += 1
                elif t == pikepdf.Name.OBJR:
                    obj = k.get("/Obj")
                    el.attributes["objrs"].append(list(obj.objgen) if obj is not None and obj.is_indirect else None)
                else:
                    cid = walk(k, eid, pg, depth + 1)
                    if cid:
                        el.children.append(cid)
        if pg is not None:
            el.pages = sorted({m[0] for m in el.attributes["mcids"] if m[0] is not None} | {pg})
        return eid

    doc_el = Element(id="orig-root", role=Role.DOCUMENT, source_adapter="existing_structure",
                     attributes={"raw_role": "StructTreeRoot", "mcids": [], "objrs": []})
    elements["orig-root"] = doc_el
    kids = root.get("/K")
    kids_list = list(kids) if isinstance(kids, pikepdf.Array) else ([kids] if kids is not None else [])
    for k in kids_list:
        cid = walk(k, "orig-root", None, 0)
        if cid:
            doc_el.children.append(cid)
    doc.original_elements = elements
    doc.original_root_id = "orig-root"
    ts.struct_elem_count = len(elements) - 1
    ts.mcid_count = mcid_total[0]
    ts.roles_used = dict(roles)

    # ParentTree read for consistency check later
    pt = root.get("/ParentTree")
    parent_tree: dict[int, Any] = {}
    if pt is not None:
        try:
            parent_tree = dict(number_tree_items(pt))
        except Exception as exc:
            ts.problems.append(f"ParentTree unreadable: {exc}")
    objgen_to_el = {e.existing_objgen: e.id for e in elements.values() if e.existing_objgen}
    resolved: dict[tuple[int, int], str] = {}
    for p in doc.pages:
        if p.existing_struct_parents is None:
            continue
        arr = parent_tree.get(p.existing_struct_parents)
        if arr is None:
            continue
        if isinstance(arr, pikepdf.Array):
            for mcid, ref in enumerate(arr):
                if isinstance(ref, pikepdf.Dictionary) and ref.is_indirect:
                    eid = objgen_to_el.get(ref.objgen)
                    if eid:
                        resolved[(p.index, mcid)] = eid
    doc.stage_state["parse.parent_tree_map"] = {f"{k[0]}:{k[1]}": v for k, v in resolved.items()}


def _check_parent_tree(doc: DocumentIR, content_mcids: dict[int, set[int]]) -> None:
    ts = doc.tagging
    if not ts.has_struct_tree:
        ts.usable = False
        return
    tree_mcids: dict[tuple[int, int], str] = {}
    for el in doc.original_elements.values():
        for pg, mcid in el.attributes.get("mcids", []):
            if pg is None:
                ts.problems.append(f"{el.id}: MCID {mcid} without page")
                continue
            if (pg, mcid) in tree_mcids:
                ts.problems.append(f"MCID {mcid} on page {pg} referenced by two elements")
            tree_mcids[(pg, mcid)] = el.id
    pmap = doc.stage_state.get("parse.parent_tree_map", {})
    mismatches = 0
    for (pg, mcid), eid in tree_mcids.items():
        if pmap.get(f"{pg}:{mcid}") != eid:
            mismatches += 1
    content_pairs = {(pg, m) for pg, ms in content_mcids.items() for m in ms}
    untagged_mcids = content_pairs - set(tree_mcids)
    dangling = set(tree_mcids) - content_pairs
    if mismatches:
        ts.problems.append(f"{mismatches} MCIDs not mapped back correctly by ParentTree")
    if untagged_mcids:
        ts.problems.append(f"{len(untagged_mcids)} MCIDs in content not referenced by the structure tree")
    if dangling:
        ts.problems.append(f"{len(dangling)} structure MCIDs not present in content streams")
    ts.parent_tree_ok = mismatches == 0 and bool(tree_mcids)
    pages_with_text = [p for p in doc.pages if p.features.char_count > 0]
    pages_tagged = [p for p in pages_with_text if p.features.has_existing_mcids]
    coverage = len(pages_tagged) / len(pages_with_text) if pages_with_text else 0.0
    untagged_glyphs = doc.stage_state.get("parse.untagged_text_glyphs", 0)
    if untagged_glyphs:
        ts.problems.append(f"{untagged_glyphs} visible glyphs are neither tagged nor artifacts")
    ts.usable = bool(ts.parent_tree_ok and not untagged_mcids and not dangling and coverage >= 0.99
                     and untagged_glyphs == 0
                     and ts.struct_elem_count > 0
                     and not any("non-standard role" in pr for pr in ts.problems))
    doc.stage_state["parse.tag_coverage"] = round(coverage, 3)


def _profile(doc: DocumentIR) -> None:
    pr = doc.profile
    for p in doc.pages:
        f = p.features
        if f.is_scanned:
            pr.scanned_pages += 1
        elif f.char_count > 0 or f.invisible_text_chars > 0:
            pr.born_digital_pages += 1
        else:
            pr.empty_pages += 1
    n = len(doc.pages)
    if pr.scanned_pages and pr.born_digital_pages:
        pr.category = "mixed"
    elif pr.scanned_pages:
        pr.category = "scanned"
    elif pr.born_digital_pages:
        pr.category = "born_digital"
    elif n:
        pr.category = "empty"
    pr.already_tagged = doc.tagging.has_struct_tree and doc.tagging.struct_elem_count > 0
    pr.existing_tags_usable = bool(doc.tagging.usable)
