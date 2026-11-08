"""PDF/UA-2 (ISO 14289-2) output for PDF 2.0 input.

The writer builds the structure with PDF 1.7 types. For a PDF 2.0 document this module turns the written
tree into a PDF/UA-2 tree; every step addresses a veraPDF ``ua2`` rule:

=====================  ==============  ==========================================================
step                   rule            change
=====================  ==============  ==========================================================
namespaces             8.2.4, 8.2.5.2  /Namespaces (PDF 2.0 + PDF 1.7); every element gets /NS.
                                       Types of the PDF 2.0 namespace go there (Document included),
                                       types that only exist in PDF 1.7 (TOC, TOCI, Quote, Code,
                                       Reference, BibEntry, ...) stay in the PDF 1.7 namespace
role map               8.2.4-3/-4      custom types are resolved to their standard type and the
                                       RoleMap is removed (Office maps e.g. /Artifact -> /Sect,
                                       i.e. remaps a standard PDF 2.0 type)
Note                   8.2.5.14        Note -> FENote (NoteType Footnote)
destinations           8.8             every internal destination (links, bookmarks, OpenAction)
                                       gets a structure destination /SD next to /D: the element
                                       that starts at the target position
TOCI                   8.2.5.8         /Ref to the element its link points to
=====================  ==============  ==========================================================

Identification (pdfuaid:part 2, rev 2024) is written by the conformance gate after veraPDF ``ua2``
reports compliance, as for PDF/UA-1.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Optional

import pikepdf

from pdfa11y.adapters.writer.ua_fixups import _is_se, _kids_raw, _Roles, _walk
from pdfa11y.ir.models import DocumentIR, Role, Severity

N = pikepdf.Name
NS_PDF2 = "http://iso.org/pdf2/ssn"
NS_PDF17 = "http://iso.org/pdf/ssn"

PDF2_TYPES = {
    "Document", "DocumentFragment", "Part", "Sect", "Div", "Aside", "NonStruct", "P", "H", "Title", "FENote",
    "Sub", "Lbl", "Span", "Em", "Strong", "Link", "Annot", "Form", "Ruby", "RB", "RT", "RP", "Warichu", "WT",
    "WP", "L", "LI", "LBody", "Table", "TR", "TH", "TD", "THead", "TBody", "TFoot", "Caption", "Figure",
    "Formula", "Artifact",
}
PDF17_ONLY = {"Art", "BlockQuote", "TOC", "TOCI", "Index", "Private", "Reference", "BibEntry", "Quote", "Code",
              "NonStruct"}
REPLACE = {"Note": "FENote"}
GROUPING = {"Document", "DocumentFragment", "Part", "Sect", "Div", "Art", "Aside", "NonStruct", "TOC", "L",
            "Table", "TBody", "THead", "TFoot", "TR"}


def target(ir: DocumentIR, requested: str = "auto") -> str:
    if requested in ("pdfua1", "pdfua2"):
        return requested
    return "pdfua2" if str(ir.source.pdf_version or "").startswith("2") else "pdfua1"


def _is_heading(t: str) -> bool:
    return t == "H" or (t.startswith("H") and t[1:].isdigit())


def apply(pdf: pikepdf.Pdf, ir: DocumentIR, report: dict, se_by_id: dict) -> None:
    changes: dict[str, int] = defaultdict(int)
    stroot = pdf.Root.get("/StructTreeRoot")
    if stroot is None:
        ir.add_issue("write.ua2_no_structure", "no structure tree: PDF/UA-2 not possible", Severity.ERROR, stage="write")
        report["ua2"] = {}
        return
    _toci_content(pdf, stroot, changes)
    _namespaces(pdf, stroot, ir, changes)
    sd = _Destinations(pdf, ir, se_by_id)
    _structure_destinations(pdf, sd, changes)
    el_of = {se.objgen: ir.elements[eid] for eid, se in se_by_id.items() if eid in ir.elements and se.is_indirect}
    el_of.update({e.existing_objgen: e for e in ir.elements.values() if e.existing_objgen and e.existing_objgen not in el_of})
    _toci_refs(pdf, stroot, sd, changes, ir, el_of, se_by_id)
    _formula_mathml(pdf, ir, se_by_id, changes)
    done = {k: v for k, v in changes.items() if v}
    report["ua2"] = done
    ir.stage_state["pdfua.target"] = "pdfua2"
    ir.add_decision(stage="write", rule="writer.pdfua2", outcome="applied",
                    reason="PDF 2.0 input -> PDF/UA-2 structure (namespaces, FENote, structure destinations)",
                    features=done)


def _formula_mathml(pdf, ir: DocumentIR, se_by_id: dict, changes) -> None:
    """MathML of a Formula as associated file (ISO 32000-2 14.13, AFRelationship Supplement; PDF/UA-2 8.2.5.29
    recommends MathML for formulas). /Alt stays the spoken alternative."""
    for eid, se in se_by_id.items():
        el = ir.elements.get(eid)
        mm = el.attributes.get("mathml") if el is not None and el.role == Role.FORMULA else None
        if not mm:
            continue
        data = mm.encode("utf-8")
        ef = pdf.make_stream(data, Type=N.EmbeddedFile, Subtype=N("/application#2Fmathml+xml"))
        ef.Params = pikepdf.Dictionary(Size=len(data))
        name = f"formula-{eid}.mml"
        fs = pdf.make_indirect(pikepdf.Dictionary(Type=N.Filespec, F=pikepdf.String(name), UF=pikepdf.String(name),
                                                  Desc=pikepdf.String("MathML of the formula"),
                                                  AFRelationship=N.Supplement, EF=pikepdf.Dictionary(F=ef, UF=ef)))
        se.AF = pikepdf.Array([fs])
        changes["formula_mathml_af"] += 1


# ---------------------------------------------------------------------------
# namespaces and role resolution
# ---------------------------------------------------------------------------


def _namespaces(pdf, stroot, ir: DocumentIR, changes) -> None:
    roles = _Roles(stroot)
    ns2 = pdf.make_indirect(pikepdf.Dictionary(Type=N.Namespace, NS=pikepdf.String(NS_PDF2)))
    ns1 = pdf.make_indirect(pikepdf.Dictionary(Type=N.Namespace, NS=pikepdf.String(NS_PDF17)))
    for se in list(_walk(stroot)):
        orig = str(se.get("/S", "")).lstrip("/")
        std = roles.std(se)
        if std in REPLACE:
            std = REPLACE[std]
            _set_attr(se, "/NoteType", N.Footnote)
            changes["note_to_fenote"] += 1
        if not (std in PDF2_TYPES or std in PDF17_ONLY or _is_heading(std)):
            ir.add_issue("write.ua2_unknown_type", f"structure type {orig!r} has no standard type; written as Span",
                         Severity.WARNING, stage="write", requirement_ids=["PER-06"])
            std = "Span"
            changes["unknown_types_to_span"] += 1
        if std != orig:
            se.S = N("/" + std)
            changes["custom_types_resolved"] += 1
        se.NS = ns2 if (std in PDF2_TYPES or _is_heading(std)) else ns1
    if "/RoleMap" in stroot:
        del stroot["/RoleMap"]
        changes["rolemap_removed"] += 1
    stroot.Namespaces = pikepdf.Array([ns2, ns1])


def _set_attr(se, key: str, value: Any) -> None:
    a = se.get("/A")
    dicts = list(a) if isinstance(a, pikepdf.Array) else [a] if a is not None else []
    for d in dicts:
        if isinstance(d, pikepdf.Dictionary) and key in d:
            d[key] = value
            return
    new = pikepdf.Dictionary({"/O": N("/Layout"), key: value})
    if a is None:
        se.A = new
    elif isinstance(a, pikepdf.Array):
        a.append(new)
    else:
        se.A = pikepdf.Array([a, new])


# ---------------------------------------------------------------------------
# structure destinations (8.8)
# ---------------------------------------------------------------------------


class _Destinations:
    """Maps a page destination to the structure element that starts at the target position."""

    def __init__(self, pdf, ir: DocumentIR, se_by_id: dict):
        self.pdf = pdf
        self.page_idx = {p.objgen: i for i, p in enumerate(pdf.pages)}
        self.by_page: dict[int, list] = defaultdict(list)
        for el in ir.elements.values():
            if el.role in (Role.ARTIFACT,) or el.bbox is None or not el.pages or el.role.value in GROUPING:
                continue
            se = se_by_id.get(el.id)
            if se is None and el.existing_objgen:
                try:
                    se = pdf.get_object(el.existing_objgen)
                except Exception:
                    se = None
            if not _is_se(se):
                continue
            ro = el.reading_order if el.reading_order is not None else 10 ** 9
            self.by_page[el.pages[0]].append((ro, el.bbox, se, el))
        for v in self.by_page.values():
            v.sort(key=lambda t: t[0])
        self._named = self._named_dests()

    def _named_dests(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        root = self.pdf.Root
        if isinstance(root.get("/Dests"), pikepdf.Dictionary):
            for k, v in root.Dests.items():
                out[k.lstrip("/")] = v
        names = root.get("/Names")
        if isinstance(names, pikepdf.Dictionary) and names.get("/Dests") is not None:
            try:
                for k, v in pikepdf.NameTree(names.Dests).items():
                    out[str(k)] = v
            except Exception:
                pass
        return out

    def explicit(self, dest) -> Optional[pikepdf.Array]:
        if isinstance(dest, (pikepdf.Name, pikepdf.String)) or isinstance(dest, str):
            key = str(dest).lstrip("/") if isinstance(dest, pikepdf.Name) else str(dest)
            dest = self._named.get(key)
        if isinstance(dest, pikepdf.Dictionary):
            dest = dest.get("/D")
        if isinstance(dest, pikepdf.Array) and len(dest) >= 2 and isinstance(dest[0], pikepdf.Dictionary):
            return dest
        return None  # remote page number or unresolvable

    def element(self, dest: pikepdf.Array):
        pi = self.page_idx.get(dest[0].objgen) if dest[0].is_indirect else None
        cands = self.by_page.get(pi, []) if pi is not None else []
        if not cands:
            return None
        top = None
        kind = str(dest[1])
        if kind in ("/XYZ", "/FitH", "/FitBH") and len(dest) > (3 if kind == "/XYZ" else 2):
            v = dest[3] if kind == "/XYZ" else dest[2]
            try:
                top = float(v) if v is not None else None
            except Exception:
                top = None
        if top is None:
            return cands[0][2]
        below = [c for c in cands if c[1].y1 <= top + 3]
        if not below:
            return cands[0][2]
        best = max(below, key=lambda c: (round(c[1].y1), -c[0]))
        return best[2]


def _with_sd(sd: _Destinations, action_or_dest, changes) -> Optional[pikepdf.Dictionary]:
    """GoTo action with /D (explicit) and /SD for a destination or GoTo action; None when not internal."""
    if isinstance(action_or_dest, pikepdf.Dictionary):
        if action_or_dest.get("/S") != N.GoTo:
            return None
        if "/SD" in action_or_dest:
            return action_or_dest
        dest = action_or_dest.get("/D")
    else:
        dest = action_or_dest
    d = sd.explicit(dest)
    if d is None:
        changes["destinations_unresolved"] += 1
        return None
    se = sd.element(d)
    if se is None:
        changes["destinations_without_element"] += 1
        return None
    changes["structure_destinations_added"] += 1
    return pikepdf.Dictionary(S=N.GoTo, D=d, SD=pikepdf.Array([se, *list(d)[1:]]))


def _structure_destinations(pdf, sd: _Destinations, changes) -> None:
    for page in pdf.pages:
        for a in page.obj.get("/Annots") or []:
            if not isinstance(a, pikepdf.Dictionary) or a.get("/Subtype") != N.Link:
                continue
            src = a.get("/A") if a.get("/A") is not None else a.get("/Dest")
            if src is None:
                continue
            new = _with_sd(sd, src, changes)
            if new is not None:
                a.A = new
                if "/Dest" in a:
                    del a["/Dest"]
    outlines = pdf.Root.get("/Outlines")
    stack = [outlines.First] if isinstance(outlines, pikepdf.Dictionary) and outlines.get("/First") is not None else []
    seen: set = set()
    while stack:
        it = stack.pop()
        if not isinstance(it, pikepdf.Dictionary) or it.objgen in seen:
            continue
        seen.add(it.objgen)
        for k in ("/Next", "/First"):
            if it.get(k) is not None:
                stack.append(it[k])
        src = it.get("/A") if it.get("/A") is not None else it.get("/Dest")
        new = _with_sd(sd, src, changes) if src is not None else None
        if new is not None:
            it.A = new
            if "/Dest" in it:
                del it["/Dest"]
    oa = pdf.Root.get("/OpenAction")
    if oa is not None:
        new = _with_sd(sd, oa, changes)
        if new is not None:
            pdf.Root.OpenAction = new


TOCI_KIDS = {"Lbl", "Reference", "NonStruct", "P", "TOC"}  # ISO/TS 32005 Table 5


def _toci_content(pdf, stroot, changes) -> None:
    """ISO 32005: TOCI holds Lbl/Reference/NonStruct/P/TOC - Word writes text and Link directly into TOCI.
    Each run of other kids (content items, Span, Link) is wrapped in one Reference."""
    roles = _Roles(stroot)
    for se in list(_walk(stroot)):
        if roles.std(se) != "TOCI":
            continue
        kids = _kids_raw(se)
        out, run = [], []

        def flush():
            if not run:
                return
            ref = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.Reference, P=se))
            if "/Pg" in se:
                ref.Pg = se.Pg
            for k in run:
                if _is_se(k):
                    k.P = ref
            ref.K = pikepdf.Array(list(run)) if len(run) > 1 else run[0]
            out.append(ref)
            run.clear()
            changes["toci_reference_wrappers"] += 1

        for k in kids:
            if _is_se(k) and roles.std(k) in TOCI_KIDS:
                flush()
                out.append(k)
            else:
                run.append(k)
        flush()
        if len(out) != len(kids) or any(a is not b for a, b in zip(out, kids)):
            se.K = pikepdf.Array(out) if len(out) > 1 else out[0]


def _norm(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKC", t or "").lower()
    # dot leader (+ page number) at the end; one character class, so no catastrophic backtracking
    t = re.sub(r"(?:\.\.|…)[.…\s]*\d*\s*$", "", t)
    return re.sub(r"[^\w]+", "", t)


def _el_text(ir: DocumentIR, el, depth: int = 0, spans: Optional[dict] = None) -> str:
    if el.text.strip() or depth > 6:
        return el.text
    spans = spans if spans is not None else _span_index(ir)
    own = " ".join(spans[c.ref_id].text for c in el.content if c.kind == "span" and c.ref_id in spans)
    kids = " ".join(_el_text(ir, ir.elements[c], depth + 1, spans) for c in el.children if c in ir.elements)
    return (own + " " + kids).strip()


def _span_index(ir: DocumentIR) -> dict:
    cached = getattr(ir, "_ua2_spans", None)
    if cached is None:
        cached = ir.span_index()
        object.__setattr__(ir, "_ua2_spans", cached)
    return cached


def _heading_by_text(ir: DocumentIR, text: str, se_by_id: dict, pdf):
    """The single heading whose text equals the TOC entry text (without dot leader and page number)."""
    key = _norm(text)
    if len(key) < 3:
        return None
    spans = _span_index(ir)
    hits = [e for e in ir.elements.values() if e.role.heading_level and _norm(_el_text(ir, e, 0, spans)) == key]
    if len(hits) != 1:
        return None
    h = hits[0]
    se = se_by_id.get(h.id)
    if se is None and h.existing_objgen:
        try:
            se = pdf.get_object(h.existing_objgen)
        except Exception:
            se = None
    return se if _is_se(se) else None


def _toci_refs(pdf, stroot, sd: _Destinations, changes, ir: Optional[DocumentIR] = None, el_of: Optional[dict] = None,
               se_by_id: Optional[dict] = None) -> None:
    roles = _Roles(stroot)
    for se in list(_walk(stroot)):
        if roles.std(se) != "TOCI" or "/Ref" in se:
            continue
        targets = []
        stack = list(_kids_raw(se))
        while stack:
            k = stack.pop()
            if isinstance(k, pikepdf.Dictionary) and k.get("/Type") == N.OBJR:
                act = k.Obj.get("/A") if isinstance(k.get("/Obj"), pikepdf.Dictionary) else None
                if isinstance(act, pikepdf.Dictionary) and isinstance(act.get("/SD"), pikepdf.Array):
                    targets.append(act.SD[0])
            elif _is_se(k):
                stack.extend(_kids_raw(k))
        if not targets and ir is not None and el_of and se.objgen in el_of:
            h = _heading_by_text(ir, _el_text(ir, el_of[se.objgen]), se_by_id or {}, pdf)
            if h is not None:
                targets.append(h)
                changes["toci_refs_by_heading_text"] += 1
        if targets:
            se.Ref = pikepdf.Array(targets[:1])
            changes["toci_refs_added"] += 1
            continue
        toc = se.get("/P")
        tk = _kids_raw(toc) if _is_se(toc) else []
        text = _el_text(ir, el_of[se.objgen]) if ir is not None and el_of and se.objgen in el_of else None
        pos = next((i for i, k in enumerate(tk) if _is_se(k) and k.objgen == se.objgen), None)
        own = _kids_raw(se)
        if text is not None and not re.sub(r"[\d\W_]+", "", text) and pos and roles.std(tk[pos - 1]) == "TOCI" \
                and own and all(_is_se(k) for k in own):
            # only dot leader / page number: the wrapped continuation line of the previous entry
            prev = tk[pos - 1]
            for k in own:
                k.P = prev
            prev.K = pikepdf.Array(_kids_raw(prev) + own)
            rest = tk[:pos] + tk[pos + 1:]
            toc.K = pikepdf.Array(rest) if len(rest) != 1 else rest[0]
            changes["toci_continuation_merged"] += 1
            continue
        if tk and tk[0].is_indirect and tk[0].objgen == se.objgen:
            # Word tags the title of the table of contents ("Inhaltsverzeichnis") as the first TOCI: it refers
            # to nothing. It is the TOC's title -> P placed before the TOC.
            par = toc.get("/P")
            pk = _kids_raw(par) if par is not None else []
            pos = next((i for i, k in enumerate(pk) if _is_se(k) and k.objgen == toc.objgen), None)
            if pos is not None:
                rest = tk[1:]
                toc.K = pikepdf.Array(rest) if len(rest) != 1 else rest[0]
                se.S = N.P
                se.P = par
                _unwrap_reference(se)
                pk.insert(pos, se)
                par.K = pikepdf.Array(pk)
                changes["toc_title_out_of_toc"] += 1
                continue
        changes["toci_without_target"] += 1


def _unwrap_reference(se) -> None:
    """A Reference that refers to nothing is dropped again (its kids move up)."""
    out = []
    for k in _kids_raw(se):
        if _is_se(k) and str(k.get("/S")) == "/Reference" and not any(
                isinstance(x, pikepdf.Dictionary) and x.get("/Type") == N.OBJR for x in _kids_raw(k)):
            for x in _kids_raw(k):
                if _is_se(x):
                    x.P = se
                out.append(x)
        else:
            out.append(k)
    se.K = pikepdf.Array(out) if len(out) != 1 else out[0]
