"""Mutationstests: gezielt verschlechterte Varianten getaggter PDFs und Prüfung der Erkennung/Monotonie."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import pikepdf

RANK = {"pass": 3, "not_applicable": 2, "inconclusive": 1, "fail": 0}


class NotApplicableMutation(Exception):
    pass


@dataclass
class Mutation:
    id: str
    description: str
    requirement: str
    expected_rules: list[str]
    fn: Callable[[pikepdf.Pdf], None]


def _elems(pdf: pikepdf.Pdf):
    root = pdf.Root.get("/StructTreeRoot")
    if root is None:
        raise NotApplicableMutation("kein Strukturbaum")
    out = []
    stack = [root.get("/K")]
    seen = set()
    while stack:
        k = stack.pop()
        if isinstance(k, pikepdf.Array):
            stack.extend(reversed(list(k)))
        elif isinstance(k, pikepdf.Dictionary) and k.get("/Type") not in (pikepdf.Name.MCR, pikepdf.Name.OBJR) and "/S" in k:
            if k.is_indirect and k.objgen in seen:
                continue
            if k.is_indirect:
                seen.add(k.objgen)
            out.append(k)
            stack.append(k.get("/K"))
    return out


def _role(e) -> str:
    return str(e.get("/S", "")).lstrip("/")


def _with_role(pdf, *roles):
    found = [e for e in _elems(pdf) if _role(e) in roles]
    if not found:
        raise NotApplicableMutation(f"keine Elemente {roles}")
    return found


def m_alt_removed(pdf):
    for e in _with_role(pdf, "Figure"):
        for k in ("/Alt", "/ActualText"):
            if k in e:
                del e[k]


def m_alt_placeholder(pdf):
    for e in _with_role(pdf, "Figure"):
        e.Alt = pikepdf.String("image")
        if "/ActualText" in e:
            del e["/ActualText"]


def m_heading_skip(pdf):
    hs = [e for e in _elems(pdf) if _role(e) in ("H1", "H2", "H3")]
    if len(hs) < 2:
        raise NotApplicableMutation("zu wenige Überschriften")
    for prev, e in zip(hs, hs[1:]):
        if int(_role(e)[1]) <= int(_role(prev)[1]) + 1:
            e.S = pikepdf.Name("/H" + str(min(6, int(_role(prev)[1]) + 3)))
            return
    raise NotApplicableMutation("kein geeigneter Übergang")


def m_tree_reversed(pdf):
    cands = [e for e in _elems(pdf) if isinstance(e.get("/K"), pikepdf.Array) and len(e.K) >= 4]
    if not cands:
        raise NotApplicableMutation("kein Container mit ≥ 4 Kindern")
    best = max(cands, key=lambda e: len(e.K))
    best.K = pikepdf.Array(list(reversed(list(best.K))))
    for e in cands:  # also reverse nested sections to disturb order thoroughly
        if e is not best and len(e.K) >= 4:
            e.K = pikepdf.Array(list(reversed(list(e.K))))


def m_parenttree_broken(pdf):
    root = pdf.Root.get("/StructTreeRoot")
    pt = root.get("/ParentTree") if root is not None else None
    if pt is None:
        raise NotApplicableMutation("kein ParentTree")
    sp = pdf.pages[0].obj.get("/StructParents")
    nums = pt.get("/Nums")
    if nums is None or sp is None:
        raise NotApplicableMutation("ParentTree ohne flaches Nums oder Seite ohne StructParents")
    for i in range(0, len(nums) - 1, 2):
        if int(nums[i]) == int(sp) and isinstance(nums[i + 1], pikepdf.Array):
            arr = nums[i + 1]
            for j in range(len(arr)):
                arr[j] = None
            return
    raise NotApplicableMutation("kein Seiteneintrag")


def m_mcid_dangling(pdf):
    for e in _elems(pdf):
        k = e.get("/K")
        if isinstance(k, int) or (isinstance(k, pikepdf.Object) and k._type_code == pikepdf.ObjectType.integer):
            e.K = 9999
            return
        if isinstance(k, pikepdf.Array):
            for i, x in enumerate(k):
                if isinstance(x, int) or (isinstance(x, pikepdf.Object) and x._type_code == pikepdf.ObjectType.integer):
                    k[i] = 9999
                    return
    raise NotApplicableMutation("keine MCID-Referenz")


def m_lang_removed(pdf):
    if "/Lang" not in pdf.Root:
        raise NotApplicableMutation("kein /Lang")
    del pdf.Root["/Lang"]


def m_lang_wrong(pdf):
    cur = str(pdf.Root.get("/Lang", "en"))
    pdf.Root.Lang = pikepdf.String("fr-FR" if not cur.startswith("fr") else "de-DE")


def m_th_to_td(pdf):
    for e in _with_role(pdf, "TH"):
        e.S = pikepdf.Name.TD
        if "/A" in e:
            del e["/A"]


def m_markinfo_removed(pdf):
    if "/MarkInfo" in pdf.Root:
        del pdf.Root["/MarkInfo"]


def m_tree_detached(pdf):
    """StructTreeRoot ohne /K: Elemente und ParentTree bleiben, sind aber vom Root nicht erreichbar."""
    st = pdf.Root.get("/StructTreeRoot")
    if st is not None and "/K" in st:
        del st["/K"]


def m_roles_nonstandard(pdf):
    for e in _with_role(pdf, "P"):
        e.S = pikepdf.Name("/MyParagraph")
    rm = pdf.Root.StructTreeRoot.get("/RoleMap")
    if rm is not None and "/MyParagraph" in rm:
        del rm["/MyParagraph"]


def _rewrite_content(pdf, page_index: int, fn) -> None:
    page = pdf.pages[page_index]
    ops = list(pikepdf.parse_content_stream(page))
    page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(fn(ops)))


def m_artifact_untagged(pdf):
    changed = False
    for pi in range(len(pdf.pages)):
        def fn(ops):
            nonlocal changed
            out, stack = [], []
            for op in ops:
                name = "INLINE IMAGE" if isinstance(op, pikepdf.ContentStreamInlineImage) else str(op.operator)
                if name in ("BMC", "BDC"):
                    is_art = str(list(op.operands)[0]) == "/Artifact"
                    stack.append(is_art)
                    if is_art:
                        changed = True
                        continue
                elif name == "EMC":
                    if stack and stack.pop():
                        continue
                out.append(op)
            return out
        _rewrite_content(pdf, pi, fn)
    if not changed:
        raise NotApplicableMutation("keine Artefakte")


def m_content_as_artifact(pdf):
    """Hide the longest paragraph: its MCIDs become /Artifact sequences and are removed from the tree (tree stays consistent)."""
    ps = _with_role(pdf, "P")
    page_index = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}

    def mcids(e):
        k = e.get("/K")
        ks = list(k) if isinstance(k, pikepdf.Array) else ([k] if k is not None else [])
        return [int(x) for x in ks if isinstance(x, int) or (isinstance(x, pikepdf.Object) and x._type_code == pikepdf.ObjectType.integer)]
    target = max(ps, key=lambda e: len(mcids(e)))
    ids = set(mcids(target))
    if not ids or "/Pg" not in target:
        raise NotApplicableMutation("kein P mit direkten MCIDs")
    pi = page_index[target.Pg.objgen]

    def fn(ops):
        out = []
        for op in ops:
            if not isinstance(op, pikepdf.ContentStreamInlineImage) and str(op.operator) == "BDC":
                o = list(op.operands)
                if len(o) > 1 and isinstance(o[1], pikepdf.Dictionary) and "/MCID" in o[1] and int(o[1].MCID) in ids:
                    out.append(pikepdf.ContentStreamInstruction([pikepdf.Name.Artifact, pikepdf.Dictionary(Type=pikepdf.Name.Layout)],
                                                                pikepdf.Operator("BDC")))
                    continue
            out.append(op)
        return out
    _rewrite_content(pdf, pi, fn)
    parent = target.P
    kids = parent.K if isinstance(parent.K, pikepdf.Array) else pikepdf.Array([parent.K])
    parent.K = pikepdf.Array([k for k in kids if not (isinstance(k, pikepdf.Dictionary) and k.is_indirect and k.objgen == target.objgen)])
    sp = pdf.pages[pi].obj.get("/StructParents")
    nums = pdf.Root.StructTreeRoot.ParentTree.get("/Nums")
    if sp is not None and nums is not None:
        for i in range(0, len(nums) - 1, 2):
            if int(nums[i]) == int(sp) and isinstance(nums[i + 1], pikepdf.Array):
                for m in ids:
                    if m < len(nums[i + 1]):
                        nums[i + 1][m] = None


def m_unicode_destroyed(pdf):
    n = 0
    for page in pdf.pages:
        for _, f in (page.obj.get("/Resources", {}).get("/Font") or {}).items():
            if "/ToUnicode" in f:
                del f["/ToUnicode"]
            if f.get("/Subtype") in (pikepdf.Name.Type1, pikepdf.Name.TrueType):
                diffs = [32] + [pikepdf.Name(f"/zz{c}") for c in range(32, 256)]
                f.Encoding = pikepdf.Dictionary(Type=pikepdf.Name.Encoding, Differences=pikepdf.Array(diffs))
                n += 1
    if not n:
        raise NotApplicableMutation("keine einfachen Fonts")


def m_spaces_as_kerning(pdf):
    """Real spaces replaced by TJ displacement (as layout programs often do): same look, no word-break characters."""
    n = 0
    for page in pdf.pages:
        fonts = page.obj.get("/Resources", {}).get("/Font") or {}
        simple = {str(k) for k, f in fonts.items() if f.get("/Subtype") in (pikepdf.Name.Type1, pikepdf.Name.TrueType)}
        out, font = [], None
        for op in pikepdf.parse_content_stream(page):
            if isinstance(op, pikepdf.ContentStreamInlineImage):
                out.append(op)
                continue
            name = str(op.operator)
            if name == "Tf":
                font = str(op.operands[0])
            if name in ("Tj", "TJ") and font in simple:
                items = [op.operands[0]] if name == "Tj" else list(op.operands[0])
                arr = []
                for it in items:
                    if isinstance(it, pikepdf.String) and b" " in bytes(it):
                        chunks = bytes(it).split(b" ")
                        for i, c in enumerate(chunks):
                            if c:
                                arr.append(pikepdf.String(c))
                            if i < len(chunks) - 1:
                                arr.append(-278)  # width of the removed space (1/1000 em)
                                n += 1
                    else:
                        arr.append(it)
                op = pikepdf.ContentStreamInstruction([pikepdf.Array(arr)], pikepdf.Operator("TJ"))
            out.append(op)
        page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(out))
    if not n:
        raise NotApplicableMutation("keine Leerzeichen in einfachen Fonts")


def m_title_removed(pdf):
    if pdf.docinfo is not None and "/Title" in pdf.docinfo:
        del pdf.docinfo["/Title"]
    with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as meta:
        if "dc:title" in meta:
            del meta["dc:title"]


def m_displaydoctitle_removed(pdf):
    vp = pdf.Root.get("/ViewerPreferences")
    if vp is None or "/DisplayDocTitle" not in vp:
        raise NotApplicableMutation("kein DisplayDocTitle")
    del vp["/DisplayDocTitle"]


def m_tabs_removed(pdf):
    n = 0
    for p in pdf.pages:
        if "/Tabs" in p.obj:
            del p.obj["/Tabs"]
            n += 1
    if not n:
        raise NotApplicableMutation("keine /Tabs")


def m_link_untagged(pdf):
    links = _with_role(pdf, "Link")
    for e in links:
        k = e.get("/K")
        ks = list(k) if isinstance(k, pikepdf.Array) else [k]
        e.K = pikepdf.Array([x for x in ks if not (isinstance(x, pikepdf.Dictionary) and x.get("/Type") == pikepdf.Name.OBJR)])
    for p in pdf.pages:
        for a in p.obj.get("/Annots", []) or []:
            if a.get("/Subtype") == pikepdf.Name.Link and "/StructParent" in a:
                del a["/StructParent"]


def m_listnumbering_removed(pdf):
    n = 0
    for e in _with_role(pdf, "L"):
        if "/A" in e:
            del e["/A"]
            n += 1
    if not n:
        raise NotApplicableMutation("kein ListNumbering")


def m_caption_misplaced(pdf):
    caps = _with_role(pdf, "Caption")
    doc = [e for e in _elems(pdf) if _role(e) == "Document"]
    if not doc:
        raise NotApplicableMutation("kein Document")
    d = doc[0]
    c = caps[0]
    par = c.P
    pk = par.K if isinstance(par.K, pikepdf.Array) else pikepdf.Array([par.K])
    par.K = pikepdf.Array([k for k in pk if not (isinstance(k, pikepdf.Dictionary) and k.is_indirect and k.objgen == c.objgen)])
    dk = list(d.K) if isinstance(d.K, pikepdf.Array) else [d.K]
    dk.insert(len(dk) // 2, c)
    d.K = pikepdf.Array(dk)
    c.P = d


def m_empty_element(pdf):
    doc = [e for e in _elems(pdf) if _role(e) == "Document"]
    if not doc:
        raise NotApplicableMutation("kein Document")
    d = doc[0]
    empty = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructElem, S=pikepdf.Name.P, P=d))
    if "/NS" in d:
        empty.NS = d.NS
    kids = list(d.K) if isinstance(d.K, pikepdf.Array) else [d.K]
    d.K = pikepdf.Array(kids + [empty])


MUTATIONS: list[Mutation] = [
    Mutation("alt_removed", "/Alt und /ActualText aller Figure entfernt", "PER-01", ["PER-01-D1", "PER-01-V1"], m_alt_removed),
    Mutation("alt_placeholder", "/Alt aller Figure durch 'image' ersetzt", "PER-01", ["PER-01-D1"], m_alt_placeholder),
    Mutation("heading_skip", "Überschriftenebene übersprungen (z. B. H1 → H4)", "PER-08", ["PER-08-D1"], m_heading_skip),
    Mutation("tree_reversed", "Kinderreihenfolge großer Container umgekehrt", "PER-09", ["PER-09-D2"], m_tree_reversed),
    Mutation("parenttree_broken", "ParentTree-Einträge von Seite 1 gelöscht", "PER-06", ["PER-06-D3"], m_parenttree_broken),
    Mutation("mcid_dangling", "MCID-Referenz im Baum auf nicht existierende MCID", "PER-06", ["PER-06-D3"], m_mcid_dangling),
    Mutation("tree_detached", "/K am StructTreeRoot entfernt (Baum abgehängt, MCIDs verwaist)", "PER-06",
             ["PER-06-D3", "PER-06-D1", "PER-06-V1"], m_tree_detached),
    Mutation("markinfo_removed", "/MarkInfo entfernt", "PER-06", ["PER-06-D1", "PER-06-V1"], m_markinfo_removed),
    Mutation("roles_nonstandard", "P ohne RoleMap in Fantasietyp umbenannt", "PER-06", ["PER-06-D2", "PER-06-V1"], m_roles_nonstandard),
    Mutation("empty_element", "leeres P-Strukturelement eingefügt", "PER-06", ["PER-06-D4"], m_empty_element),
    Mutation("lang_removed", "/Lang entfernt", "UND-01", ["UND-01-D1", "UND-01-V1"], m_lang_removed),
    Mutation("lang_wrong", "/Lang auf falsche Sprache gesetzt", "UND-01", ["UND-01-D2"], m_lang_wrong),
    Mutation("th_to_td", "Tabellenkopf TH zu TD", "PER-13", ["PER-13-D2", "PER-13-V1"], m_th_to_td),
    Mutation("artifact_untagged", "Artefaktmarkierungen entfernt (Inhalt weder getaggt noch Artefakt)", "PER-03",
             ["PER-03-D1", "PER-03-V1"], m_artifact_untagged),
    Mutation("content_as_artifact", "Längster Absatz als Artefakt markiert und aus dem Baum entfernt", "PER-03",
             ["PER-03-D2"], m_content_as_artifact),
    Mutation("unicode_destroyed", "ToUnicode entfernt und Encoding auf unbekannte Glyphnamen gesetzt", "PER-19",
             ["PER-19-D1", "PER-19-D3", "PER-19-V1"], m_unicode_destroyed),
    Mutation("spaces_as_kerning", "Leerzeichen durch TJ-Verschiebung ersetzt (Wortgrenzen nur geometrisch)", "UND-03",
             ["UND-03-D2"], m_spaces_as_kerning),
    Mutation("title_removed", "Titel aus XMP und Info entfernt", "OPE-04", ["OPE-04-D1", "OPE-04-V1"], m_title_removed),
    Mutation("displaydoctitle_removed", "DisplayDocTitle entfernt", "OPE-04", ["OPE-04-D1", "OPE-04-V1"], m_displaydoctitle_removed),
    Mutation("tabs_removed", "/Tabs entfernt", "OPE-08", ["OPE-08-D1", "OPE-08-V1"], m_tabs_removed),
    Mutation("link_untagged", "OBJR der Links entfernt", "OPE-07", ["OPE-07-D1", "OPE-07-V1"], m_link_untagged),
    Mutation("listnumbering_removed", "ListNumbering entfernt", "PER-11", ["PER-11-D1", "PER-11-V1"], m_listnumbering_removed),
    Mutation("caption_misplaced", "Caption aus der Abbildung in die Mitte von Document verschoben", "PER-04", ["PER-04-D1", "PER-04-V1"],
             m_caption_misplaced),
]


def apply(seed: Path, mutation: Mutation, out: Path) -> Path:
    with pikepdf.open(seed) as pdf:
        mutation.fn(pdf)
        out.parent.mkdir(parents=True, exist_ok=True)
        pdf.save(out)
    return out


def _req(rep, rid):
    return next(q for q in rep.requirements if q.id == rid)


def _rule(rep, rule_id):
    for q in rep.requirements:
        for r in q.rules:
            if r.rule_id == rule_id:
                return r
    return None


def run_suite(seeds: list[Path], work: Path, use_verapdf: bool = True, only: Optional[list[str]] = None) -> list[dict]:
    from pdfeval.runner import evaluate
    rows = []
    for seed in seeds:
        base = evaluate(seed, use_verapdf=use_verapdf, verapdf_profiles=("ua2",))
        for m in MUTATIONS:
            if only and m.id not in only:
                continue
            out = work / f"{seed.stem}__{m.id}.pdf"
            try:
                apply(seed, m, out)
            except NotApplicableMutation as exc:
                rows.append({"seed": seed.name, "mutation": m.id, "requirement": m.requirement, "status": "not_applicable_to_seed",
                             "reason": str(exc)})
                continue
            mut = evaluate(out, use_verapdf=use_verapdf, verapdf_profiles=("ua2",))
            rb, ra = _req(base, m.requirement), _req(mut, m.requirement)
            own = [r for r in m.expected_rules if not r.endswith("-V1")]
            val = [r for r in m.expected_rules if r.endswith("-V1")]
            own_detected = [r for r in own if (_rule(mut, r) and _rule(mut, r).status == "fail" and
                                               (_rule(base, r) is None or _rule(base, r).status != "fail"))]
            v_status = {r: (_rule(base, r).status if _rule(base, r) else None, _rule(mut, r).status if _rule(mut, r) else None) for r in
                        [f"{m.requirement}-V1"] if _rule(mut, r)}
            t_ok = rb.t_score is None or ra.t_score is None or ra.t_score <= rb.t_score + 1e-9
            rank_ok = RANK[ra.status] <= RANK[rb.status]
            rows.append({
                "seed": seed.name, "mutation": m.id, "description": m.description, "requirement": m.requirement,
                "expected_rules": ",".join(own), "detected_by": ",".join(own_detected) or "",
                "detected": bool(own_detected), "status_before": rb.status, "status_after": ra.status,
                "t_before": rb.t_score, "t_after": ra.t_score, "monotonic": t_ok and rank_ok,
                "validator_rule": ",".join(v_status) if v_status else "", "validator_before": next(iter(v_status.values()))[0] if v_status else None,
                "validator_after": next(iter(v_status.values()))[1] if v_status else None,
                "validator_detected": bool(v_status) and next(iter(v_status.values()))[1] == "fail" and next(iter(v_status.values()))[0] != "fail",
                "validator_expected": bool(val), "Q_before": base.scores["Q"], "T_before": base.scores["T"], "T_after": mut.scores["T"],
                "status": "ok"})
    return rows


def write_table(rows: list[dict], out_csv: Path, out_md: Path) -> None:
    keys = ["seed", "mutation", "requirement", "expected_rules", "detected", "detected_by", "status_before", "status_after",
            "t_before", "t_after", "monotonic", "validator_rule", "validator_before", "validator_after", "validator_detected", "status", "reason"]
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    lines = ["| Seed | Mutation | Anf. | erwartete Regel | erkannt (eigen) | Status vorher → nachher | t vorher → nachher | monoton | veraPDF erkannt |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r.get("status") != "ok":
            lines.append(f"| {r['seed']} | {r['mutation']} | {r['requirement']} | – | nicht anwendbar ({r.get('reason')}) | | | | |")
            continue
        fmt = lambda v: "–" if v is None else f"{v:.2f}"
        vd = "ja" if r["validator_detected"] else ("nein" if r["validator_rule"] else "keine V-Regel")
        lines.append(f"| {r['seed']} | {r['mutation']} | {r['requirement']} | {r['expected_rules']} | {'ja (' + r['detected_by'] + ')' if r['detected'] else '**nein**'} "
                     f"| {r['status_before']} → {r['status_after']} | {fmt(r['t_before'])} → {fmt(r['t_after'])} | {'ja' if r['monotonic'] else '**nein**'} | {vd} |")
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _ = json
