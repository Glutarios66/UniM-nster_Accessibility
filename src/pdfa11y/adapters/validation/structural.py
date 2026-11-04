"""Independent structural checker for tagged-PDF invariants.

This module deliberately does NOT import anything from the writer: it parses
the output PDF from scratch with pikepdf so that writer bugs cannot hide
themselves.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional

import pikepdf

from pdfa11y.adapters.validation.checks import CheckResult, CheckStatus
from pdfa11y.pdfutil import STANDARD_ROLES, number_tree_items, pdf_text

PAINT = {"Tj", "TJ", "'", '"', "S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "Do", "sh", "INLINE IMAGE"}
TEXT_OPS = {"Tj", "TJ", "'", '"'}
PLACEHOLDER_ALT = re.compile(r"^\s*(image|picture|graphic|figure|photo|img|bild|grafik|abbildung)?\s*\d*\s*$|\.(png|jpe?g|gif|tiff?|bmp)\s*$", re.I)
LANG_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


class _Tree:
    def __init__(self, pdf: pikepdf.Pdf):
        self.pdf = pdf
        self.page_index = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
        self.root = pdf.Root.get("/StructTreeRoot")
        rm = self.root.get("/RoleMap") if self.root is not None else None
        self.role_map = {str(k): str(v) for k, v in rm.items()} if rm is not None else {}
        self.elems: list[dict[str, Any]] = []
        self.mcid_refs: dict[tuple[int, int], list[int]] = defaultdict(list)  # (page, mcid) -> elem idx
        self.objr: list[tuple[int, tuple[int, int]]] = []
        self.problems: list[str] = []
        self.objgen_idx: dict[tuple[int, int], int] = {}
        if self.root is not None:
            k = self.root.get("/K")
            for kid in (list(k) if isinstance(k, pikepdf.Array) else [k] if k is not None else []):
                self._walk(kid, None, None, 0)

    def std_role(self, s: str) -> str:
        seen = set()
        while s.lstrip("/") not in STANDARD_ROLES and s in self.role_map and s not in seen:
            seen.add(s)
            s = self.role_map[s]
        return s.lstrip("/")

    def _walk(self, node, parent: Optional[int], pg: Optional[int], depth: int) -> None:
        if depth > 300 or not isinstance(node, pikepdf.Dictionary):
            return
        if node.is_indirect and node.objgen in self.objgen_idx:
            self.problems.append(f"struct element {node.objgen} reachable twice")
            return
        idx = len(self.elems)
        raw = str(node.get("/S", "/?"))
        if "/Pg" in node:
            pg = self.page_index.get(node.Pg.objgen, pg)
        e = {"idx": idx, "raw": raw, "role": self.std_role(raw), "parent": parent, "children": [], "pg": pg,
             "alt": pdf_text(node.get("/Alt")), "actual": pdf_text(node.get("/ActualText")),
             "lang": pdf_text(node.get("/Lang")), "mcids": [], "objr": [], "obj": node, "A": node.get("/A"),
             "seq": []}
        self.elems.append(e)
        if node.is_indirect:
            self.objgen_idx[node.objgen] = idx
        if parent is not None:
            self.elems[parent]["children"].append(idx)
        k = node.get("/K")
        kids = list(k) if isinstance(k, pikepdf.Array) else ([k] if k is not None else [])
        for kid in kids:
            if isinstance(kid, int) or (isinstance(kid, pikepdf.Object) and kid._type_code == pikepdf.ObjectType.integer):
                if pg is None:
                    self.problems.append(f"MCID {int(kid)} in element without /Pg")
                    continue
                e["mcids"].append((pg, int(kid)))
                e["seq"].append(("mcid", pg, int(kid)))
                self.mcid_refs[(pg, int(kid))].append(idx)
            elif isinstance(kid, pikepdf.Dictionary):
                t = kid.get("/Type")
                if t == pikepdf.Name.MCR:
                    kpg = self.page_index.get(kid.Pg.objgen, pg) if "/Pg" in kid else pg
                    if kpg is None:
                        self.problems.append("MCR without page")
                        continue
                    e["mcids"].append((kpg, int(kid.MCID)))
                    e["seq"].append(("mcid", kpg, int(kid.MCID)))
                    self.mcid_refs[(kpg, int(kid.MCID))].append(idx)
                elif t == pikepdf.Name.OBJR:
                    o = kid.get("/Obj")
                    if o is not None and o.is_indirect:
                        e["objr"].append(o.objgen)
                        self.objr.append((idx, o.objgen))
                else:
                    e["seq"].append(("elem", len(self.elems)))
                    self._walk(kid, idx, pg, depth + 1)


def _content_scan(pdf: pikepdf.Pdf) -> dict[str, Any]:
    res: dict[str, Any] = {"mcids": defaultdict(Counter), "untagged_paint": Counter(), "tagged_paint": 0,
                           "artifact_paint": 0, "artifact_in_tagged": 0, "nested_mcid": 0, "unbalanced": 0,
                           "untagged_text": Counter(), "mcid_text_ops": defaultdict(int), "artifact_text_ops": 0}
    for pi, page in enumerate(pdf.pages):
        try:
            ops = pikepdf.parse_content_stream(page)
        except Exception:
            res["unbalanced"] += 1
            continue
        stack: list[tuple[Optional[int], bool]] = []
        for op in ops:
            name = "INLINE IMAGE" if isinstance(op, pikepdf.ContentStreamInlineImage) else str(op.operator)
            if name in ("BDC", "BMC"):
                operands = list(op.operands)
                tag = str(operands[0]) if operands else ""
                mcid = None
                if name == "BDC" and len(operands) > 1:
                    props = operands[1]
                    if isinstance(props, pikepdf.Name):
                        props = page.obj.get("/Resources", {}).get("/Properties", {}).get(props)
                    if isinstance(props, pikepdf.Dictionary) and "/MCID" in props:
                        mcid = int(props.MCID)
                in_mcid = any(m is not None for m, _ in stack)
                in_art = any(a for _, a in stack)
                if mcid is not None:
                    if in_mcid:
                        res["nested_mcid"] += 1
                    if in_art:
                        res["artifact_in_tagged"] += 1
                    res["mcids"][pi][mcid] += 1
                if tag == "/Artifact" and in_mcid:
                    res["artifact_in_tagged"] += 1
                stack.append((mcid, tag == "/Artifact"))
            elif name == "EMC":
                if stack:
                    stack.pop()
                else:
                    res["unbalanced"] += 1
            elif name in PAINT:
                mcid = next((m for m, _ in reversed(stack) if m is not None), None)
                art = any(a for _, a in stack)
                if mcid is not None:
                    res["tagged_paint"] += 1
                    if name in TEXT_OPS:
                        res["mcid_text_ops"][(pi, mcid)] += 1
                elif art:
                    res["artifact_paint"] += 1
                    if name in TEXT_OPS:
                        res["artifact_text_ops"] += 1
                else:
                    res["untagged_paint"][pi] += 1
                    if name in TEXT_OPS:
                        res["untagged_text"][pi] += 1
        if stack:
            res["unbalanced"] += len(stack)
    return res


def _ok(cid, title, reqs, measured=None, evidence=None, **kw) -> CheckResult:
    return CheckResult(check_id=cid, title=title, requirement_ids=reqs, method="structural:pikepdf",
                       status=CheckStatus.PASS, measured=measured or {}, evidence=evidence or [], **kw)


def _fail(cid, title, reqs, kind="invalid_implementation", measured=None, evidence=None, severity="error", **kw) -> CheckResult:
    return CheckResult(check_id=cid, title=title, requirement_ids=reqs, method="structural:pikepdf",
                       status=CheckStatus.FAIL if severity == "error" else CheckStatus.WARNING, severity=severity,
                       failure_kind=kind, measured=measured or {}, evidence=evidence or [], **kw)


def _na(cid, title, reqs, why) -> CheckResult:
    return CheckResult(check_id=cid, title=title, requirement_ids=reqs, method="structural:pikepdf",
                       status=CheckStatus.NOT_APPLICABLE, applicable=False, evidence=[why])


def run_structural_checks(pdf_path: Path) -> list[CheckResult]:
    out: list[CheckResult] = []
    with pikepdf.open(pdf_path) as pdf:
        tree = _Tree(pdf)
        scan = _content_scan(pdf)
        mi = pdf.Root.get("/MarkInfo")
        marked = bool(mi is not None and mi.get("/Marked", False))
        n_pages = len(pdf.pages)

        # S01 structure tree present
        if tree.root is None or not tree.elems:
            out.append(_fail("S01", "Structure tree present and document marked", ["PER-06", "ROB-01"], "absent_feature",
                             {"struct_tree": tree.root is not None, "marked": marked}))
            no_tree = True
        else:
            no_tree = False
            st = _ok if marked else _fail
            out.append(st("S01", "Structure tree present and document marked", ["PER-06", "ROB-01"],
                          {"struct_elems": len(tree.elems), "marked": marked,
                           "suspects": bool(mi is not None and mi.get("/Suspects", False))}))

        # S02 roles valid
        bad_roles = [e["raw"] for e in tree.elems if e["role"] not in STANDARD_ROLES]
        if no_tree:
            out.append(_na("S02", "Structure types are standard or role-mapped", ["ROB-02"], "no structure tree"))
        elif bad_roles:
            out.append(_fail("S02", "Structure types are standard or role-mapped", ["ROB-02"],
                             measured={"non_standard": dict(Counter(bad_roles))}))
        else:
            out.append(_ok("S02", "Structure types are standard or role-mapped", ["ROB-02"],
                           {"roles": dict(Counter(e["role"] for e in tree.elems))}))

        # S03 MCID <-> structure <-> ParentTree consistency
        if no_tree:
            out.append(_na("S03", "Marked content, structure and ParentTree are consistent", ["ROB-03"], "no structure tree"))
        else:
            problems = list(tree.problems)
            content_pairs = {(pi, m) for pi, c in scan["mcids"].items() for m in c}
            dup_content = sum(1 for pi, c in scan["mcids"].items() for m, k in c.items() if k > 1)
            tree_pairs = set(tree.mcid_refs)
            multi_owner = sum(1 for v in tree.mcid_refs.values() if len(v) > 1)
            orphan_content = content_pairs - tree_pairs
            dangling = tree_pairs - content_pairs
            pt = tree.root.get("/ParentTree")
            ptmap = dict(number_tree_items(pt)) if pt is not None else {}
            pt_bad = 0
            pt_checked = 0
            for pi, page in enumerate(pdf.pages):
                sp = page.obj.get("/StructParents")
                mcids = scan["mcids"].get(pi, {})
                if not mcids:
                    continue
                if sp is None:
                    problems.append(f"page {pi} has MCIDs but no /StructParents")
                    pt_bad += len(mcids)
                    continue
                arr = ptmap.get(int(sp))
                for m in mcids:
                    pt_checked += 1
                    ref = arr[m] if isinstance(arr, pikepdf.Array) and m < len(arr) else None
                    owner = tree.mcid_refs.get((pi, m), [])
                    if ref is None or not isinstance(ref, pikepdf.Dictionary) or not ref.is_indirect or \
                            tree.objgen_idx.get(ref.objgen) not in owner:
                        pt_bad += 1
            # annotations
            annot_bad = 0
            for idx, og in tree.objr:
                try:
                    a = pdf.get_object(og)
                    sp = a.get("/StructParent")
                    ref = ptmap.get(int(sp)) if sp is not None else None
                    if ref is None or not ref.is_indirect or tree.objgen_idx.get(ref.objgen) != idx:
                        annot_bad += 1
                except Exception:
                    annot_bad += 1
            measured = {"content_mcids": len(content_pairs), "tree_mcids": len(tree_pairs),
                        "orphan_content_mcids": len(orphan_content), "dangling_tree_mcids": len(dangling),
                        "duplicate_content_mcids": dup_content, "mcids_with_multiple_owners": multi_owner,
                        "parent_tree_mismatches": pt_bad, "parent_tree_checked": pt_checked,
                        "objr_mismatches": annot_bad, "nested_mcid": scan["nested_mcid"],
                        "unbalanced_mc": scan["unbalanced"], "tree_problems": problems[:10]}
            bad = (orphan_content or dangling or dup_content or multi_owner or pt_bad or annot_bad or scan["nested_mcid"]
                   or scan["unbalanced"] or problems)
            out.append((_fail if bad else _ok)("S03", "Marked content, structure and ParentTree are consistent",
                                               ["ROB-03"], measured=measured))

        # S04 every painted object is tagged or an artifact
        untagged = sum(scan["untagged_paint"].values())
        total_paint = untagged + scan["tagged_paint"] + scan["artifact_paint"]
        m = {"paint_ops": total_paint, "tagged": scan["tagged_paint"], "artifact": scan["artifact_paint"],
             "untagged": untagged, "untagged_text_ops": sum(scan["untagged_text"].values()),
             "artifact_inside_tagged": scan["artifact_in_tagged"],
             "pages_with_untagged": sorted(scan["untagged_paint"])[:20]}
        tagged_text = sum(scan["mcid_text_ops"].values())
        art_ratio = scan["artifact_text_ops"] / max(1, tagged_text + scan["artifact_text_ops"])
        m["artifact_text_ops"] = scan["artifact_text_ops"]
        m["artifact_text_ratio"] = round(art_ratio, 3)
        if total_paint == 0:
            out.append(_na("S04", "All content is tagged or marked as artifact", ["PER-03", "PER-06"], "no painted content"))
        else:
            out.append((_ok if untagged == 0 and scan["artifact_in_tagged"] == 0 else _fail)(
                "S04", "All content is tagged or marked as artifact", ["PER-03", "PER-06"],
                measured=m, kind="absent_feature" if no_tree else "invalid_implementation"))

        if art_ratio > 0.3:
            out.append(_fail("S04b", "Plausible share of text marked as artifact", ["PER-03", "PER-06"],
                             measured={"artifact_text_ratio": round(art_ratio, 3)}, severity="warning",
                             evidence=["more than 30% of text operators are artifacts: real content may be hidden"]))
        # S05 figures have alternative text
        figs = [e for e in tree.elems if e["role"] == "Figure"]
        if not figs:
            out.append(_na("S05", "Figures have alternative text", ["PER-01", "PER-02"], "no Figure elements"))
        else:
            missing = [e["idx"] for e in figs if not (e["alt"].strip() or e["actual"].strip())]
            placeholder = [e["alt"] for e in figs if e["alt"].strip() and PLACEHOLDER_ALT.search(e["alt"])]
            m = {"figures": len(figs), "missing_alt": len(missing), "placeholder_alt": placeholder[:5]}
            if missing:
                out.append(_fail("S05", "Figures have alternative text", ["PER-01", "PER-02"], "absent_feature", m))
            elif placeholder:
                out.append(_fail("S05", "Figures have alternative text", ["PER-01", "PER-02"], "invalid_implementation", m,
                                 severity="warning"))
            else:
                out.append(_ok("S05", "Figures have alternative text", ["PER-01", "PER-02"], m))

        # S06 headings & hierarchy
        hs = [e for e in tree.elems if re.fullmatch(r"H[1-6]", e["role"])]
        generic_h = [e for e in tree.elems if e["role"] == "H"]
        levels = [int(e["role"][1]) for e in _doc_order(tree, hs)]
        skips = [(a, b) for a, b in zip(levels, levels[1:]) if b > a + 1]
        m = {"headings": len(hs), "levels": dict(Counter(levels)), "skipped_levels": skips[:10],
             "first_level": levels[0] if levels else None, "generic_H": len(generic_h)}
        if no_tree:
            out.append(_na("S06", "Headings are tagged with a consistent hierarchy", ["PER-08", "OPE-06"], "no tree"))
        elif not hs:
            out.append(_fail("S06", "Headings are tagged with a consistent hierarchy", ["PER-08", "OPE-06"], "absent_feature",
                             m, severity="warning" if n_pages <= 1 else "error"))
        elif skips or (hs and generic_h):
            out.append(_fail("S06", "Headings are tagged with a consistent hierarchy", ["PER-08", "OPE-06"],
                             measured=m, severity="warning"))
        else:
            out.append(_ok("S06", "Headings are tagged with a consistent hierarchy", ["PER-08", "OPE-06"], m))

        # S07 paragraphs / text grouping
        ps = [e for e in tree.elems if e["role"] == "P"]
        empty = [e for e in tree.elems if not e["mcids"] and not e["children"] and not e["objr"] and e["role"] not in ("TD", "TH")]
        m = {"paragraphs": len(ps), "empty_elements": len(empty),
             "grouping_elements": sum(1 for e in tree.elems if e["role"] in ("Sect", "Div", "Part", "Art"))}
        if no_tree:
            out.append(_na("S07", "Paragraphs and grouping elements", ["PER-07", "PER-10"], "no tree"))
        else:
            out.append((_ok if ps and not empty else _fail)("S07", "Paragraphs and grouping elements", ["PER-07", "PER-10"],
                                                            measured=m, severity="warning"))

        # S08 lists
        ls = [e for e in tree.elems if e["role"] == "L"]
        if not ls:
            out.append(_na("S08", "Lists are well-formed (L > LI > Lbl/LBody)", ["PER-11"], "no L elements"))
        else:
            bad = []
            for e in ls:
                kids = [tree.elems[c]["role"] for c in e["children"]]
                if not kids or any(k not in ("LI", "L", "Caption") for k in kids):
                    bad.append(("L", kids[:5]))
                for c in e["children"]:
                    li = tree.elems[c]
                    if li["role"] == "LI":
                        kk = [tree.elems[x]["role"] for x in li["children"]]
                        if not kk or any(k not in ("Lbl", "LBody") for k in kk):
                            bad.append(("LI", kk[:5]))
            out.append((_fail if bad else _ok)("S08", "Lists are well-formed (L > LI > Lbl/LBody)", ["PER-11"],
                                               measured={"lists": len(ls), "malformed": bad[:5]}))

        # S09 tables
        ts = [e for e in tree.elems if e["role"] == "Table"]
        if not ts:
            out.append(_na("S09", "Tables have rows, cells and headers", ["PER-13"], "no Table elements"))
        else:
            issues = []
            for t in ts:
                rows = []
                for c in t["children"]:
                    r = tree.elems[c]
                    if r["role"] == "TR":
                        rows.append(r)
                    elif r["role"] in ("THead", "TBody", "TFoot"):
                        rows.extend(tree.elems[x] for x in r["children"] if tree.elems[x]["role"] == "TR")
                    elif r["role"] != "Caption":
                        issues.append(f"Table child {r['role']}")
                if not rows:
                    issues.append("table without TR")
                ths = 0
                widths = []
                for r in rows:
                    w = 0
                    for c in r["children"]:
                        ce = tree.elems[c]
                        if ce["role"] not in ("TH", "TD"):
                            issues.append(f"TR child {ce['role']}")
                        ths += ce["role"] == "TH"
                        cs = 1
                        a = ce["A"]
                        if isinstance(a, pikepdf.Dictionary) and "/ColSpan" in a:
                            cs = int(a.ColSpan)
                        w += cs
                    widths.append(w)
                if ths == 0:
                    issues.append("table without TH")
                if widths and len(set(widths)) > 1:
                    issues.append(f"irregular row widths {sorted(set(widths))} (row spans or malformed)")
            hard = [i for i in issues if "irregular" not in i]
            out.append((_fail if hard else _ok)("S09", "Tables have rows, cells and headers", ["PER-13"],
                                                measured={"tables": len(ts), "issues": issues[:10]},
                                                severity="error" if hard else "info"))

        # S10 links / annotations
        annots = []
        for pi, page in enumerate(pdf.pages):
            for a in page.obj.get("/Annots", []) or []:
                if isinstance(a, pikepdf.Dictionary):
                    annots.append((pi, a))
        links = [(pi, a) for pi, a in annots if a.get("/Subtype") == pikepdf.Name.Link]
        if not annots:
            out.append(_na("S10", "Links/annotations are tagged with alternate descriptions", ["OPE-07"], "no annotations"))
        else:
            objr = {og for _, og in tree.objr}
            untagged = [pi for pi, a in annots if a.get("/Subtype") != pikepdf.Name.Popup and
                        (not a.is_indirect or a.objgen not in objr)]
            link_struct_bad = 0
            for _, a in links:
                if a.is_indirect and a.objgen in objr:
                    idx = next(i for i, og in tree.objr if og == a.objgen)
                    if tree.elems[idx]["role"] != "Link":
                        link_struct_bad += 1
            no_contents = [pi for pi, a in links if not pdf_text(a.get("/Contents")).strip()]
            tabs_bad = [pi for pi, page in enumerate(pdf.pages) if page.obj.get("/Annots") and page.obj.get("/Tabs") != pikepdf.Name.S]
            m = {"annotations": len(annots), "links": len(links), "untagged": len(untagged),
                 "link_not_in_Link_element": link_struct_bad, "links_without_contents": len(no_contents),
                 "pages_without_Tabs_S": tabs_bad[:10]}
            bad = untagged or link_struct_bad or no_contents or tabs_bad
            out.append((_fail if bad else _ok)("S10", "Links/annotations are tagged with alternate descriptions",
                                               ["OPE-07", "OPE-05"], measured=m))

        # S11 language
        lang = pdf_text(pdf.Root.get("/Lang"))
        if lang and LANG_RE.match(lang):
            out.append(_ok("S11", "Document language is specified", ["UND-01"], {"lang": lang}))
        else:
            out.append(_fail("S11", "Document language is specified", ["UND-01"], "absent_feature" if not lang else
                             "invalid_implementation", {"lang": lang or None}))

        # S12 title
        title_xmp = None
        try:
            title_xmp = pdf.open_metadata().get("dc:title")
        except Exception:
            pass
        vp = pdf.Root.get("/ViewerPreferences")
        ddt = bool(vp is not None and vp.get("/DisplayDocTitle", False))
        m = {"xmp_title": str(title_xmp) if title_xmp else None, "display_doc_title": ddt,
             "info_title": pdf_text(pdf.docinfo.get("/Title")) if pdf.docinfo is not None else None}
        out.append((_ok if title_xmp and ddt else _fail)("S12", "Title in metadata and displayed", ["OPE-04"], measured=m,
                                                         kind="absent_feature"))

        # S13 fonts embedded / Unicode mappable
        fonts = _fonts(pdf)
        not_emb = sorted({f for f, emb, _ in fonts if not emb})
        no_uni = sorted({f for f, _, uni in fonts if not uni})
        m = {"fonts": len(fonts), "not_embedded": not_emb[:10], "without_unicode_map": no_uni[:10]}
        if not fonts:
            out.append(_na("S13", "Fonts embedded and text Unicode-mappable", ["PER-19", "ROB-04"], "no fonts"))
        else:
            out.append((_ok if not not_emb and not no_uni else _fail)(
                "S13", "Fonts embedded and text Unicode-mappable", ["PER-19", "ROB-04"], measured=m,
                severity="error" if not_emb else "warning",
                evidence=["Font embedding cannot be repaired without the font program; reported, not fixed."] if not_emb else []))

        # S14 navigation aids (bookmarks) for multi-page docs
        has_outline = "/Outlines" in pdf.Root and pdf.Root.Outlines.get("/First") is not None
        if n_pages < 2:
            out.append(_na("S14", "Navigation aids (bookmarks) for multi-page documents", ["OPE-05"], "single page"))
        else:
            out.append((_ok if has_outline else _fail)("S14", "Navigation aids (bookmarks) for multi-page documents",
                                                        ["OPE-05"], measured={"outlines": has_outline, "pages": n_pages},
                                                        severity="warning", kind="absent_feature"))

        # S15 text availability (scanned pages without text)
        empty_text_pages = []
        for pi, page in enumerate(pdf.pages):
            has_text = sum(v for (p, _), v in scan["mcid_text_ops"].items() if p == pi) + scan["untagged_text"].get(pi, 0)
            if not has_text:
                imgs = page.obj.get("/Resources", {}).get("/XObject", {})
                if imgs and any(x.get("/Subtype") == pikepdf.Name.Image for _, x in imgs.items()):
                    empty_text_pages.append(pi)
        out.append((_ok if not empty_text_pages else _fail)("S15", "Pages with images carry real text (OCR where needed)",
                                                            ["PER-19"], measured={"image_only_pages": empty_text_pages[:20]},
                                                            kind="absent_feature"))
    return out


def _doc_order(tree: _Tree, items: list[dict]) -> list[dict]:
    order: dict[int, int] = {}
    counter = [0]

    def visit(i: int) -> None:
        order[i] = counter[0]
        counter[0] += 1
        for c in tree.elems[i]["children"]:
            visit(c)
    for e in tree.elems:
        if e["parent"] is None:
            visit(e["idx"])
    return sorted(items, key=lambda e: order.get(e["idx"], 0))


def _used_font_names(stream_owner) -> set[str]:
    """Font resource names active when a text-showing operator is executed."""
    names = set()
    cur = None
    try:
        for op in pikepdf.parse_content_stream(stream_owner):
            if isinstance(op, pikepdf.ContentStreamInlineImage):
                continue
            name = str(op.operator)
            if name == "Tf" and op.operands:
                cur = str(op.operands[0])
            elif name in TEXT_OPS and cur is not None:
                names.add(cur)
    except Exception:
        return {"*"}
    return names


def _fonts(pdf: pikepdf.Pdf) -> list[tuple[str, bool, bool]]:
    """Fonts actually selected (Tf) in page/form content - unused resources are ignored."""
    out = []
    seen = set()

    def visit(res, used, depth=0):
        if res is None or depth > 6:
            return
        for name, f in (res.get("/Font") or {}).items():
            if "*" not in used and str(name) not in used:
                continue
            key = f.objgen if f.is_indirect else id(f)
            if key in seen:
                continue
            seen.add(key)
            sub = f.get("/Subtype")
            desc = f.get("/FontDescriptor")
            enc = f.get("/Encoding")
            if sub == pikepdf.Name.Type0:
                desc = f.DescendantFonts[0].get("/FontDescriptor")
            emb = sub == pikepdf.Name.Type3 or (desc is not None and any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3")))
            uni = "/ToUnicode" in f or (sub != pikepdf.Name.Type0 and enc is not None and
                                        (isinstance(enc, pikepdf.Name) or "/Differences" not in enc)) or \
                  (sub in (pikepdf.Name.Type1, pikepdf.Name.TrueType) and enc is None)
            out.append((str(f.get("/BaseFont", "?")).lstrip("/"), bool(emb), bool(uni)))
        for _, x in (res.get("/XObject") or {}).items():
            if x.get("/Subtype") == pikepdf.Name.Form:
                visit(x.get("/Resources"), _used_font_names(x), depth + 1)

    for page in pdf.pages:
        visit(page.obj.get("/Resources"), _used_font_names(page))
    return out
