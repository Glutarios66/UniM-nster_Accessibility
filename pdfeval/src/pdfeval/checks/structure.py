"""Strukturprüfungen direkt auf den PDF-Objekten (PER-03, PER-06, PER-07, PER-09, PER-10, PER-20)."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from pdfeval.checks.base import CheckContext, Finding, check

M = "structural:pikepdf+pdfminer"
GROUPING = {"Part", "Art", "Sect", "Div", "Aside", "DocumentFragment", "BlockQuote"}
INLINE_OR_TEXT = {"P", "H", "H1", "H2", "H3", "H4", "H5", "H6", "Span", "Link", "Lbl", "Em", "Strong", "Title", "Code",
                  "Quote", "Reference", "Sub", "Annot"}
ARTIFACT_TYPES = {"Pagination", "Layout", "Page", "Inline", "Background"}
ARTIFACT_SUBTYPES = {"Header", "Footer", "Watermark", "PageNum", "Bates", "LineNum", "Redaction"}


def _no_tree(ctx: CheckContext) -> list[Finding] | None:
    if not ctx.facts.has_struct_tree or not ctx.facts.elems:
        return [Finding("not_applicable", "Kein Structure Tree vorhanden (siehe PER-06-D1).", M)]
    return None


@check("struct_tree_present")
def struct_tree_present(ctx: CheckContext, rule) -> list[Finding]:
    f = ctx.facts
    out = [Finding("pass" if f.has_struct_tree and f.elems else "fail",
                   f"/StructTreeRoot {'vorhanden' if f.has_struct_tree else 'fehlt'}; {len(f.elems)} Strukturelemente",
                   M, obj="Catalog /StructTreeRoot", hint=None if f.has_struct_tree else rule.remediation),
           Finding("pass" if f.marked else "fail", f"/MarkInfo /Marked = {f.marked}", M, obj="Catalog /MarkInfo")]
    if f.suspects:
        out.append(Finding("fail", "/MarkInfo /Suspects = true (Tagging als unzuverlässig markiert)", M, obj="Catalog /MarkInfo"))
    else:
        out.append(Finding("pass", "/Suspects nicht gesetzt oder false", M, obj="Catalog /MarkInfo"))
    return out


@check("structure_types_valid")
def structure_types_valid(ctx: CheckContext, rule) -> list[Finding]:
    nt = _no_tree(ctx)
    if nt:
        return nt
    by_raw: dict[str, list] = defaultdict(list)
    for e in ctx.facts.elems:
        by_raw[e.raw_role].append(e)
    out = []
    for raw, els in sorted(by_raw.items()):
        e = els[0]
        if e.role_error:
            out.append(Finding("fail", f"Strukturtyp '{raw}' ({len(els)}×): {e.role_error}", M, element=ctx.elem_label(e.idx),
                               evidence=f"RoleMap: {ctx.facts.role_map.get(raw)}"))
        elif e.role == "H" and ctx.standard == "ua2":
            out.append(Finding("fail", f"Generisches H ({len(els)}×) ist in PDF/UA-2 nicht zulässig (8.2.5.12)", M,
                               element=ctx.elem_label(e.idx)))
        else:
            mapped = f" → {e.role}" if e.role != raw else ""
            out.append(Finding("pass", f"'{raw}'{mapped} ({len(els)}×, Namespace {e.ns})", M))
    return out


@check("mcid_parenttree_integrity")
def mcid_parenttree_integrity(ctx: CheckContext, rule) -> list[Finding]:
    f = ctx.facts
    has_mcids = any(s.mcid is not None for p in f.pages for s in p.mcseqs)
    # Auch ohne erreichbare Elemente prüfen, wenn Inhalt MCIDs trägt oder ein ParentTree existiert:
    # sonst bliebe ein vom Root abgehängter Baum (StructTreeRoot ohne /K) unentdeckt.
    if not f.has_struct_tree or (not f.elems and not has_mcids and not f.parent_tree):
        return [Finding("not_applicable", "Kein Structure Tree vorhanden (siehe PER-06-D1).", M)]
    owners = ctx.mcid_owner()
    elem_by_objgen = {e.objgen: e.idx for e in f.elems if e.objgen}
    out: list[Finding] = []
    for p in f.pages:
        content = Counter(s.mcid for s in p.mcseqs if s.mcid is not None)
        nested = [s.mcid for s in p.mcseqs if s.mcid is not None and s.nested_in_mcid]
        arr = f.parent_tree.get(p.struct_parents) if p.struct_parents is not None else None
        for mcid, n in sorted(content.items()):
            problems = []
            if n > 1:
                problems.append(f"MCID kommt {n}× im Inhalt vor")
            if mcid in nested:
                problems.append("verschachtelt in anderer MCID-Sequenz")
            own = owners.get((p.index, mcid), [])
            if not own:
                problems.append("wird von keinem Strukturelement referenziert")
            elif len(own) > 1:
                problems.append(f"wird von {len(own)} Strukturelementen referenziert")
            if p.struct_parents is None:
                problems.append("Seite hat kein /StructParents")
            else:
                ref = arr[mcid] if isinstance(arr, list) and mcid < len(arr) else None
                if ref is None:
                    problems.append("ParentTree-Eintrag fehlt")
                elif ref not in elem_by_objgen:
                    problems.append("ParentTree verweist auf ein Element, das vom StructTreeRoot aus nicht erreichbar ist")
                elif own and elem_by_objgen.get(ref) != own[0]:
                    problems.append("ParentTree verweist auf anderes Element")
            out.append(Finding("fail" if problems else "pass", "; ".join(problems) if problems else "konsistent", M,
                               page=p.index, obj=f"MCID {mcid}",
                               element=ctx.elem_label(own[0]) if own else None))
        tree_only = sorted(m for (pg, m) in owners if pg == p.index and m not in content)
        for m in tree_only:
            out.append(Finding("fail", "Baum referenziert MCID, die im Inhalt nicht existiert", M, page=p.index,
                               obj=f"MCID {m}", element=ctx.elem_label(owners[(p.index, m)][0])))
    # OBJR <-> StructParent
    objr = f.objr_owner()
    for p in f.pages:
        for a in p.annots:
            if a.objgen is None or a.objgen not in objr:
                continue
            own = objr[a.objgen][0]
            ref = f.parent_tree.get(a.struct_parent) if a.struct_parent is not None else None
            ok = isinstance(ref, tuple) and elem_by_objgen.get(ref) == own
            out.append(Finding("pass" if ok else "fail", "OBJR/StructParent konsistent" if ok else
                               ("Annotation ohne /StructParent" if a.struct_parent is None else "ParentTree-Eintrag der Annotation falsch"),
                               M, page=p.index, obj=f"Annot p{p.index + 1}#{a.index} ({a.subtype})", element=ctx.elem_label(own)))
    if any(k[0] == "mcr_stream" for e in f.elems for k in e.kids):
        out.append(Finding("inconclusive", "MCIDs in Form-XObjects (MCR mit /Stm) werden nicht aufgelöst", M))
    if f.parent_tree_error:
        out.append(Finding("fail", f.parent_tree_error, M, obj="/ParentTree"))
    if not out:
        out.append(Finding("not_applicable", "Keine MCIDs oder OBJR vorhanden", M))
    return out


@check("struct_tree_wellformed")
def struct_tree_wellformed(ctx: CheckContext, rule) -> list[Finding]:
    nt = _no_tree(ctx)
    if nt:
        return nt
    f = ctx.facts
    out = []
    roots = [f.elems[i] for i in f.root_kids]
    ok_root = len(roots) == 1 and ctx.role(roots[0]) == "Document"
    if ok_root or ctx.standard == "ua2":
        out.append(Finding("pass" if ok_root else "fail",
                           "Einziges Wurzelkind ist Document" if ok_root else
                           f"Wurzel hat {len(roots)} Kinder: {[ctx.role(r) for r in roots][:5]} (erwartet: genau ein Document)",
                           M, obj="/StructTreeRoot /K"))
    else:  # ISO 14289-1 verlangt kein Document-Wurzelelement (erst ISO 14289-2 8.2.5.2)
        out.append(Finding("not_applicable", f"Wurzel hat {len(roots)} Kinder: {[ctx.role(r) for r in roots][:5]} – "
                           "PDF/UA-1 verlangt kein einziges Document-Wurzelelement", M, obj="/StructTreeRoot /K"))
    bad_parent = [e for e in f.elems if not e.parent_ok]
    out.append(Finding("pass" if not bad_parent else "fail",
                       "Alle /P-Einträge zeigen auf den tatsächlichen Elternknoten" if not bad_parent else
                       f"{len(bad_parent)} Elemente mit falschem/fehlendem /P", M,
                       element=ctx.elem_label(bad_parent[0].idx) if bad_parent else None))
    for err in f.struct_errors:
        out.append(Finding("fail", err, M))
    for e in f.elems:
        if not e.kids and ctx.role(e) not in ("TD", "TH"):
            out.append(Finding("fail", "Leeres Strukturelement", M, page=e.page, element=ctx.elem_label(e.idx)))
    if len(out) == 2 + len(f.struct_errors):
        out.append(Finding("pass", f"keine leeren Elemente unter {len(f.elems)}", M))
    return out


@check("content_tagged_or_artifact")
def content_tagged_or_artifact(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    owners = ctx.mcid_owner()
    # MCIDs in Form-XObjects (MCR mit /Stm) werden nicht aufgelöst -> verwaiste MCIDs dann nur inconclusive
    xobj_mcr = any(k[0] == "mcr_stream" for e in ctx.facts.elems for k in e.kids)
    for p in ctx.facts.pages:
        paints = [x for x in p.paints]
        invisible = [g for g in p.glyphs if g.render_mode in (3, 7) and g.text.strip()]
        if not paints and not invisible:
            continue
        untagged = [x for x in paints if x.mcid is None and not x.artifact]
        untagged_inv = [g for g in invisible if g.mcid is None and not g.artifact]
        # Marked Content mit MCID, aber ohne erreichbares Strukturelement, ist kein „echter“ Inhalt (ISO 14289-2 8.2.2)
        orphan = [x for x in paints if x.mcid is not None and not x.artifact and (p.index, x.mcid) not in owners]
        kinds = Counter(x.kind for x in untagged)
        n = len(untagged) + len(untagged_inv)
        if n == 0 and not orphan:
            out.append(Finding("pass", f"{len(paints)} Malvorgänge, alle getaggt oder Artefakt", M, page=p.index))
        if n:
            ev = ", ".join(f"{k}: {v}" for k, v in sorted(kinds.items()))
            if untagged_inv:
                ev += f", unsichtbarer Text: {len(untagged_inv)}"
            out.append(Finding("fail", f"{n} Malvorgänge weder getaggt noch Artefakt", M, page=p.index, evidence=ev,
                               hint=rule.remediation))
        if orphan:
            mc = sorted({x.mcid for x in orphan})
            out.append(Finding("inconclusive" if xobj_mcr else "fail",
                               f"{len(orphan)} Malvorgänge in Marked Content, dessen MCID keinem erreichbaren Strukturelement gehört",
                               M, page=p.index, evidence=f"MCIDs: {mc[:12]}", hint=rule.remediation))
    if not out:
        out.append(Finding("not_applicable", "Kein gezeichneter Inhalt", M))
    return out


@check("artifact_properties_valid")
def artifact_properties_valid(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        for s in p.mcseqs:
            if s.artifact:
                probs = []
                t, st = s.props.get("Type"), s.props.get("Subtype")
                if t is not None and t not in ARTIFACT_TYPES:
                    probs.append(f"ungültiger /Type {t}")
                if st is not None and st not in ARTIFACT_SUBTYPES:
                    probs.append(f"ungültiger /Subtype {st}")
                if s.nested_in_mcid:
                    probs.append("Artefakt innerhalb getaggter MCID-Sequenz")
                out.append(Finding("fail" if probs else "pass", "; ".join(probs) or f"Artefakt ({t or '-'}/{st or '-'})", M,
                                   page=p.index, obj="Artifact-Sequenz"))
            elif s.mcid is not None and s.nested_in_artifact:
                out.append(Finding("fail", "MCID-Sequenz innerhalb einer Artefaktsequenz", M, page=p.index, obj=f"MCID {s.mcid}"))
    excluded = ("Header", "Footer", "Watermark", "PageNum", "Bates", "LineNum")
    for p in ctx.facts.pages:
        visible = [g for g in p.glyphs if g.render_mode not in (3, 7)]
        tpaints = [x for x in p.paints if x.kind == "text"]  # 1:1 with visible glyphs (same order)
        hidden = [g for g, x in zip(visible, tpaints) if x.artifact and g.text.isalpha()
                  and 0.1 * p.height < (g.bbox[1] + g.bbox[3]) / 2 < 0.9 * p.height
                  and (x.artifact_props or {}).get("Subtype") not in excluded]
        if len(hidden) >= 40:
            out.append(Finding("fail", f"{len(hidden)} Buchstaben Fließtext im mittleren Seitenbereich als Artefakt markiert "
                               "(vermutlich echter Inhalt verborgen)", "heuristic:layout", page=p.index,
                               evidence="".join(g.text for g in hidden[:60])))
    if not out:
        out.append(Finding("not_applicable", "Keine Artefaktsequenzen", M))
    return out


@check("grouping_valid")
def grouping_valid(ctx: CheckContext, rule) -> list[Finding]:
    nt = _no_tree(ctx)
    if nt:
        return nt
    out = []
    for e in ctx.facts.elems:
        r = ctx.role(e)
        if r not in GROUPING:
            continue
        probs = []
        if not e.kids:
            probs.append("leer")
        anc = ctx.ancestors_roles(e.parent)
        bad = [a for a in anc if a in INLINE_OR_TEXT]
        if bad:
            probs.append(f"liegt innerhalb von {bad[0]}")
        out.append(Finding("fail" if probs else "pass", "; ".join(probs) or "gültig", M, page=e.page, element=ctx.elem_label(e.idx)))
    if not out:
        out.append(Finding("not_applicable", "Keine Gruppierungselemente", M))
    return out


def _text_mcids(ctx: CheckContext) -> dict[tuple[int, int], str]:
    out = {}
    for p in ctx.facts.pages:
        for m, t in p.mcid_text().items():
            if t.strip():
                out[(p.index, m)] = t
    return out


@check("content_reachable_once")
def content_reachable_once(ctx: CheckContext, rule) -> list[Finding]:
    nt = _no_tree(ctx)
    if nt:
        return nt
    owners = ctx.mcid_owner()
    out = []
    for (pg, m), t in sorted(_text_mcids(ctx).items()):
        n = len(owners.get((pg, m), []))
        out.append(Finding("pass" if n == 1 else "fail",
                           "genau einmal erreichbar" if n == 1 else ("nicht im Baum erreichbar" if n == 0 else f"{n}× erreichbar"),
                           M, page=pg, obj=f"MCID {m}", evidence=t[:80]))
    for p in ctx.facts.pages:
        loose = [g for g in p.glyphs if g.text.strip() and g.mcid is None and not g.artifact]
        if loose:
            out.append(Finding("fail", f"{len(loose)} Zeichen echten Texts liegen außerhalb von MCID-Sequenzen", M,
                               page=p.index, evidence="".join(g.text for g in loose[:60])))
    if not out:
        out.append(Finding("not_applicable", "Kein Text", M))
    return out


@check("paragraphs_present")
def paragraphs_present(ctx: CheckContext, rule) -> list[Finding]:
    nt = _no_tree(ctx)
    if nt:
        return nt
    f = ctx.facts
    # v1.1.0 (ADR-0026): Text in Elementen, die keinen Absatz brauchen (Inhaltsverzeichnis, Liste, Tabelle,
    # Überschrift, Abbildung, Formel), zählt nicht als Fließtext – ein reines Inhaltsverzeichnis (01030000000018,
    # korrekt TOC/TOCI) hat zu Recht kein P
    no_p = {"TOC", "TOCI", "L", "LI", "Lbl", "LBody", "Table", "TR", "TH", "TD", "THead", "TBody", "TFoot", "H", "H1",
            "H2", "H3", "H4", "H5", "H6", "Title", "Figure", "Formula", "Caption"}
    owner_ok: dict = {}

    def flow(p, g) -> bool:
        idx = ctx.elem_of_mcid(p.index, g.mcid)
        if idx is None:
            return True
        if idx not in owner_ok:
            owner_ok[idx] = not (set(ctx.ancestors_roles(idx)) & no_p)
        return owner_ok[idx]
    text_chars = sum(len(g.text.strip()) for p in f.pages for g in p.glyphs
                     if not g.artifact and g.render_mode not in (3, 7) and flow(p, g))
    ps = ctx.elems_with_role("P")
    out = []
    if text_chars >= 200:
        out.append(Finding("pass" if ps else "fail", f"{len(ps)} P-Elemente bei {text_chars} Zeichen Fließtext "
                           "(ohne Text in Inhaltsverzeichnis, Listen, Tabellen, Überschriften)", M))
    mtext = {p.index: p.mcid_text() for p in f.pages}
    for e in ps:
        txt = "".join(mtext.get(k[1], {}).get(k[2], "") for k in e.kids if k[0] == "mcid").strip()
        has = bool(txt) or any(k[0] in ("elem", "objr") for k in e.kids)
        if not has:
            out.append(Finding("fail", "P ohne Inhalt", M, page=e.page, element=ctx.elem_label(e.idx)))
    for e in f.elems:
        if ctx.role(e) in GROUPING:
            direct = "".join(mtext.get(k[1], {}).get(k[2], "") for k in e.kids if k[0] == "mcid").strip()
            if len(direct) > 30:
                out.append(Finding("fail", "Fließtext liegt direkt in einem Gruppierungselement statt in P", M, page=e.page,
                                   element=ctx.elem_label(e.idx), evidence=direct[:80]))
    if ps and len(out) == (1 if text_chars >= 200 else 0):
        out.append(Finding("pass", "alle P-Elemente haben Inhalt", M))
    if not out:
        out.append(Finding("not_applicable", "Zu wenig Text", M))
    return out


@check("reflow_prerequisites")
def reflow_prerequisites(ctx: CheckContext, rule) -> list[Finding]:
    f = ctx.facts
    vis = [g for p in f.pages for g in p.glyphs if g.text.strip() and g.render_mode not in (3, 7) and not g.artifact]
    if not vis:
        return [Finding("not_applicable", "Kein sichtbarer Text", M)]
    out = [Finding("pass" if f.has_struct_tree and f.marked else "fail", f"getaggt: {f.has_struct_tree}, Marked: {f.marked}", M)]
    owners = ctx.mcid_owner()
    covered = sum(1 for g in vis if g.mcid is not None and (g.page, g.mcid) in owners)
    ratio = covered / len(vis)
    thr = ctx.thresholds["reflow_text_coverage"]
    out.append(Finding("pass" if ratio >= thr else "fail", f"{ratio:.1%} des sichtbaren Texts im Strukturbaum (Schwelle {thr:.0%})", M))
    bad = sum(1 for g in vis if g.text.startswith("(cid:") or "�" in g.text)
    out.append(Finding("pass" if bad == 0 else "fail", f"{bad} Zeichen ohne Unicode-Abbildung", M))
    for e in ctx.elems_with_role("Figure"):
        t = f.elem_text(e.idx)
        if len(t) > 200 and running_text(t):
            out.append(Finding("fail", "Abbildung enthält Fließtext (nicht umbrechbar)", M, page=e.page, element=ctx.elem_label(e.idx),
                               evidence=t[:80]))
    return out


SENTENCE_END = re.compile(r"(?<=[.!?])[\"”’)]?\s+")
ALPHA_WORD = re.compile(r"[^\W\d_]{2,}")


def running_text(t: str, min_sentences: int = 2, min_words: int = 5) -> bool:
    """PER-20-D1 1.1.0: Fließtext = mindestens zwei Sätze (je >= 5 Wörter aus Buchstaben, Satzzeichen am Ende).
    Diagrammbeschriftungen (Achsenwerte, Legende, Kategorien) haben keine Sätze; für Diagramme, Karten und
    Schaubilder gilt die Ausnahme von WCAG 1.4.10 (zweidimensionales Layout)."""
    parts = SENTENCE_END.split(t.strip())
    n = sum(1 for p in parts if p.rstrip()[-1:] in ".!?" and len(ALPHA_WORD.findall(p)) >= min_words)
    return n >= min_sentences


@check("structure_order_plausible")
def structure_order_plausible(ctx: CheckContext, rule) -> list[Finding]:
    nt = _no_tree(ctx)
    if nt:
        return nt
    f = ctx.facts
    out = []
    order = f.doc_order()
    for p in f.pages:
        boxes: dict[int, list] = {}
        for g in p.glyphs:
            if g.mcid is not None and g.text.strip() and not g.artifact:
                boxes.setdefault(g.mcid, []).append(g.bbox)
        if not boxes:
            continue
        mcid_box = {m: (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)) for m, bs in boxes.items()}
        seq = []
        for i in order:
            e = f.elems[i]
            bbs = [mcid_box[k[2]] for k in e.kids if k[0] == "mcid" and k[1] == p.index and k[2] in mcid_box]
            if bbs:
                seq.append((min(b[0] for b in bbs), min(b[1] for b in bbs), max(b[2] for b in bbs), max(b[3] for b in bbs)))
        comparable = backward = 0
        for a, b in zip(seq, seq[1:]):
            ov = min(a[2], b[2]) - max(a[0], b[0])
            if ov < 0.3 * min(a[2] - a[0], b[2] - b[0]):
                continue
            comparable += 1
            line = max(a[3] - a[1], 6.0) if a[3] - a[1] < 40 else 12.0
            if b[3] > a[3] + 0.5 * line:
                backward += 1
        if comparable < 4:
            continue
        frac = backward / comparable
        out.append(Finding("pass" if frac <= 0.2 else "fail", f"{backward} von {comparable} Übergängen innerhalb einer Spalte springen "
                           f"nach oben ({frac:.0%}, Schwelle 20 %)", "heuristic:layout", page=p.index))
    if not out:
        out.append(Finding("not_applicable", "Keine Seiten mit ausreichend vergleichbaren Elementen", "heuristic:layout"))
    return out


# --- ADR-0017: one block element must not interleave two text columns -----------------------------------------------
BLOCK_ROLES = {"P", "H", "H1", "H2", "H3", "H4", "H5", "H6", "LBody", "Lbl", "Caption", "BlockQuote", "Note", "TOCI"}


def _own_glyphs(ctx: CheckContext, idx: int) -> dict[int, list]:
    """Visible glyphs of an element and its inline descendants, per page, in *structure* order: the order of the
    marked-content references in the tree (what a screen reader reads), and content order inside one MCID."""
    order: dict[int, dict[int, int]] = defaultdict(dict)  # page -> mcid -> position in the tree

    def rec(i: int, depth: int) -> None:
        if depth > 50:
            return
        for k in ctx.facts.elems[i].kids:
            if k[0] == "mcid":
                order[k[1]].setdefault(k[2], len(order[k[1]]))
            elif k[0] == "elem" and ctx.role(ctx.facts.elems[k[1]]) not in BLOCK_ROLES:
                rec(k[1], depth + 1)
    rec(idx, 0)
    out: dict[int, list] = {}
    for pg, pos in order.items():
        gl = [g for g in ctx.facts.pages[pg].glyphs if g.mcid in pos and g.text.strip() and not g.artifact
              and g.upright and not g.rotated]
        if gl:
            out[pg] = sorted(gl, key=lambda g: (pos[g.mcid], g.seq))
    return out


def _rows_of(glyphs: list, em: float) -> list[list]:
    rows: list[list] = []
    for g in sorted(glyphs, key=lambda g: -(g.bbox[1] + g.bbox[3]) / 2):
        c = (g.bbox[1] + g.bbox[3]) / 2
        if rows and abs(c - (rows[-1][0].bbox[1] + rows[-1][0].bbox[3]) / 2) <= 0.5 * em:
            rows[-1].append(g)
        else:
            rows.append([g])
    return rows


def _words(row: list, em: float) -> int:
    xs = sorted(row, key=lambda g: g.bbox[0])
    return 1 + sum(1 for a, b in zip(xs, xs[1:]) if b.bbox[0] - a.bbox[2] > 0.15 * em)


def interleaved_columns(glyphs: list) -> tuple[int, int] | None:
    """(switches, rows) when the glyphs of one block form two columns of running text side by side, separated by an
    empty vertical stripe; switches = how often the content order changes side. None when there are no such columns.
    Running text: >= 3 rows per side, >= 2 rows at the same height on both sides, median >= 4 words per row."""
    if len(glyphs) < 20:
        return None
    em = sorted(g.size for g in glyphs)[len(glyphs) // 2] or 10.0
    iv = sorted((g.bbox[0], g.bbox[2]) for g in glyphs)
    gaps, end = [], iv[0][1]
    for a, b in iv[1:]:
        if a > end:
            gaps.append((end, a))
        end = max(end, b)
    best = None
    for a, b in gaps:
        if b - a < 0.5 * em:
            continue
        cut = (a + b) / 2
        left = [g for g in glyphs if g.bbox[2] <= cut]
        right = [g for g in glyphs if g.bbox[0] >= cut]
        lr, rr = _rows_of(left, em), _rows_of(right, em)
        if len(lr) < 3 or len(rr) < 3:
            continue
        lc = [(r[0].bbox[1] + r[0].bbox[3]) / 2 for r in lr]
        rc = [(r[0].bbox[1] + r[0].bbox[3]) / 2 for r in rr]
        if sum(1 for c in lc if any(abs(c - d) <= 0.5 * em for d in rc)) < 2:
            continue
        med = lambda rows: sorted(_words(r, em) for r in rows)[len(rows) // 2]  # noqa: E731
        if med(lr) < 4 or med(rr) < 4:
            continue
        side = ["L" if g.bbox[2] <= cut else "R" for g in glyphs if g.bbox[2] <= cut or g.bbox[0] >= cut]
        switches = sum(1 for x, y in zip(side, side[1:]) if x != y)
        if best is None or switches > best[0]:
            best = (switches, len(lr) + len(rr))
    return best


@check("blocks_not_interleaved")
def blocks_not_interleaved(ctx: CheckContext, rule) -> list[Finding]:
    nt = _no_tree(ctx)
    if nt:
        return nt
    out = []
    for e in ctx.facts.elems:
        if ctx.role(e) not in BLOCK_ROLES:
            continue
        for pg, gl in _own_glyphs(ctx, e.idx).items():
            r = interleaved_columns(gl)
            if r is None:
                continue
            switches, rows = r
            text = "".join(g.text for g in gl)[:80]
            ok = switches <= 2   # reading one column, then the other (or back once)
            out.append(Finding("pass" if ok else "fail",
                               f"{ctx.role(e)} über zwei Textspalten: {switches} Seitenwechsel in der Strukturreihenfolge "
                               f"({rows} Zeilen){'' if ok else ' - die Spalten sind zeilenweise verschränkt'}",
                               "heuristic:layout", page=pg, evidence=None if ok else f"„{text}…“"))
    if not out:
        return [Finding("not_applicable", "Kein Blockelement erstreckt sich über zwei Textspalten", "heuristic:layout")]
    return out
