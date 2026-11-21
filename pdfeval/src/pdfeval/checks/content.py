"""Inhaltsbezogene Strukturprüfungen (PER-01, PER-04, PER-05, PER-08, PER-11–PER-14)."""

from __future__ import annotations

import re

from pdfeval.checks.base import CheckContext, Finding, check, is_placeholder_alt

M = "structural:pikepdf+pdfminer"
M_H = "heuristic:layout"
CAPTION_RE = re.compile(r"^\s*(figure|fig\.?|abbildung|abb\.?|table|tab\.?|tabelle|chart|diagramm|grafik)\s*\d+(\.\d+)*\s*[:.–—-]", re.I)
BULLET_RE = re.compile(r"^\s*([•◦▪▫‣⁃●○■□∙·\-–—*]|\(cid:\d+\))\s+\S")
ENUM_RE = re.compile(r"^\s*\(?(\d{1,3}|[a-z]|[ivx]{1,4})[.)]\s+\S", re.I)
MATH_FONT_RE = re.compile(r"CMMI|CMSY|CMEX|MSAM|MSBM|STIXMath|STIXTwoMath|CambriaMath|Cambria-Math|XITSMath|LatinModernMath|"
                          r"LMMath|Asana|MathematicalPi|RSFS|ESINT|TeXGyre\w*Math", re.I)
CAPTION_PARENTS = {"Figure", "Table", "Formula", "L", "Part", "Div", "Aside", "Sect", "Art"}
HEADING_ROLES = {"H1", "H2", "H3", "H4", "H5", "H6", "H", "Title"}
EQ_LABEL_RE = re.compile(r"^\s*\(\d{1,3}\)\s")  # equation number "(1) ..."
CAPTION_KEY_RE = re.compile(r"^\s*(figure|fig\.?|abbildung|abb\.?|table|tab\.?|tabelle|chart|diagramm|grafik)\s*(\d+(?:\.\d+)*)", re.I)


def _caption_key(text: str):
    """("fig", "2") for "Figure 2. ...", "Abb. 2: ..."; ("tab", "3") for tables; None otherwise."""
    m = CAPTION_KEY_RE.match(text or "")
    if not m:
        return None
    w = m.group(1).lower()
    kind = "tab" if w.startswith("tab") else "fig"
    return kind, m.group(2)


def _short_heading(ctx: CheckContext, line) -> bool:
    """The heading element of the line has at most 80 characters, does not end with ",", ";" or "." and does not
    continue in lower case - a real heading, not a numbered list item tagged as a heading ("2. 1,40 € Beitrag für den
    Studierendensport,", "5. Ein Rechtsanspruch ... besteht nicht.", "1. die Ordnung ist nicht ...")."""
    for m in line.mcids:
        idx = ctx.elem_of_mcid(line.page, m)
        if idx is not None:
            t = (ctx.facts.elem_text(idx, 200) or "").strip()
            rest = re.sub(r"^\s*\(?(\d{1,3}|[a-z]|[ivx]{1,4})[.)]\s+", "", t, flags=re.I)
            # a sentence ("... besteht nicht.") or a continuation in lower case is a list item, not a heading
            return 0 < len(t) <= 80 and not t.endswith((",", ";", ".")) and not rest[:1].islower()
    return False


def _line_roles(ctx: CheckContext, line) -> list[str]:
    roles: list[str] = []
    for m in line.mcids:
        idx = ctx.elem_of_mcid(line.page, m)
        if idx is not None:
            roles.extend(ctx.ancestors_roles(idx))
    return roles


@check("figure_alt_present")
def figure_alt_present(ctx: CheckContext, rule) -> list[Finding]:
    figs = ctx.elems_with_role("Figure")
    if not figs:
        return [Finding("not_applicable", "Keine Figure-Elemente", M)]
    out = []
    for e in figs:
        alt = e.alt if e.alt and e.alt.strip() else e.actual_text
        if alt is None or not alt.strip():
            out.append(Finding("fail", "Figure ohne /Alt und /ActualText", M, page=e.page, element=ctx.elem_label(e.idx),
                               hint=rule.remediation))
        elif is_placeholder_alt(alt):
            out.append(Finding("fail", "Alternativtext ist ein Platzhalter", M, page=e.page, element=ctx.elem_label(e.idx),
                               evidence=repr(alt[:80]), hint=rule.remediation))
        else:
            out.append(Finding("pass", "Alternativtext vorhanden", M, page=e.page, element=ctx.elem_label(e.idx), evidence=alt[:120]))
    return out


TRANSPARENT = {"Div", "NonStruct"}
CAPTION_EFFECTIVE_PARENTS = {"Figure", "Table", "Formula", "L", "Part", "Sect"}


def _flat_children(ctx: CheckContext, idx: int, depth: int = 0) -> list[int]:
    out: list[int] = []
    for c in ctx.facts.elems[idx].children:
        if ctx.role(ctx.facts.elems[c]) in TRANSPARENT and depth < 20:
            out.extend(_flat_children(ctx, c, depth + 1))
        else:
            out.append(c)
    return out


@check("caption_placement")
def caption_placement(ctx: CheckContext, rule) -> list[Finding]:
    """PDF/UA-2 8.2.5.27 mit ISO/TS 32005-Semantik: Div/NonStruct sind für die Eltern-Kind-Beziehung transparent."""
    caps = ctx.elems_with_role("Caption")
    if not caps:
        return [Finding("not_applicable", "Keine Caption-Elemente", M)]
    out = []
    for c in caps:
        par = c.parent
        while par is not None and ctx.role(ctx.facts.elems[par]) in TRANSPARENT:
            par = ctx.facts.elems[par].parent
        if par is None:
            out.append(Finding("fail", "Caption ohne (nicht-transparentes) Elternelement", M, page=c.page, element=ctx.elem_label(c.idx)))
            continue
        prole = ctx.role(ctx.facts.elems[par])
        flat = _flat_children(ctx, par)
        pos = flat.index(c.idx) if c.idx in flat else -1
        first_last = pos in (0, len(flat) - 1)
        if prole in CAPTION_EFFECTIVE_PARENTS and first_last:
            out.append(Finding("pass", f"erstes/letztes Kind von {prole}", M, page=c.page, element=ctx.elem_label(c.idx)))
        else:
            why = (f"wirksames Elternelement {prole} darf keine Caption enthalten" if prole not in CAPTION_EFFECTIVE_PARENTS
                   else f"Caption ist Kind {pos + 1} von {len(flat)} in {prole} (erstes oder letztes Kind erforderlich; Div ist transparent)")
            out.append(Finding("fail", why, M, page=c.page, element=ctx.elem_label(c.idx), hint="Caption als erstes oder letztes Kind "
                               "der zugehörigen Figure/Table einordnen."))
    return out


@check("caption_text_tagged")
def caption_text_tagged(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    captioned: dict[int, set] = {}  # page -> caption keys of tagged Caption elements (1.1.0)
    for e in ctx.elems_with_role("Caption"):
        key = _caption_key(ctx.facts.elem_text(e.idx, 60))
        for pg in (ctx.facts.elem_pages(e.idx) or []):
            if key:
                captioned.setdefault(pg, set()).add(key)
    for p in ctx.facts.pages:
        for ln in p.lines:
            if ln.invisible or ln.artifact_ratio > 0.5 or len(ln.text) > 300 or not CAPTION_RE.match(ln.text):
                continue
            roles = _line_roles(ctx, ln) if ctx.facts.has_struct_tree else []
            ok = "Caption" in roles
            if not ok and _caption_key(ln.text) in captioned.get(p.index, set()):
                out.append(Finding("not_applicable", "weitere Titelzeile zu einer Abbildung/Tabelle, deren Unterschrift "
                                   "bereits als Caption getaggt ist", M_H, page=p.index, evidence=ln.text[:100]))
                continue
            out.append(Finding("pass" if ok else "fail", "als Caption getaggt" if ok else
                               f"Unterschrift nicht als Caption getaggt (Rollen: {roles[:3] or 'ungetaggt'})", M_H, page=p.index,
                               evidence=ln.text[:100]))
    if not out:
        out.append(Finding("not_applicable", "Keine Bild-/Tabellenunterschriften erkannt", M_H))
    return out


@check("media_alternatives")
def media_alternatives(ctx: CheckContext, rule) -> list[Finding]:
    f = ctx.facts
    media_files = [e for e in f.embedded_files if e["subtype"].split("/")[0] in ("audio", "video")]
    if not f.media_annots and not media_files:
        return [Finding("not_applicable", "Keine eingebetteten Medien", M)]
    out = []
    for a in f.media_annots:
        ok = bool(a.contents and a.contents.strip())
        out.append(Finding("pass" if ok else "fail", f"{a.subtype}-Annotation {'mit' if ok else 'ohne'} /Contents", M, page=a.page,
                           obj=f"Annot p{a.page + 1}#{a.index}", evidence=(a.contents or "")[:100]))
    for e in media_files:
        ok = bool(e["desc"])
        out.append(Finding("pass" if ok else "fail", f"Mediendatei {e['name']} {'mit' if ok else 'ohne'} /Desc", M, obj=e["name"]))
    out.append(Finding("inconclusive", "Untertitel, Audiodeskription und Transkript innerhalb der Medien sind nicht statisch prüfbar "
                       "(manuelle Prüfung)", M))
    return out


@check("heading_hierarchy")
def heading_hierarchy(ctx: CheckContext, rule) -> list[Finding]:
    order = [i for i in ctx.facts.doc_order() if ctx.role(ctx.facts.elems[i]) in ("H1", "H2", "H3", "H4", "H5", "H6", "H")]
    if not order:
        return [Finding("not_applicable", "Keine Überschriftenelemente", M)]
    out = []
    roles = [ctx.role(ctx.facts.elems[i]) for i in order]
    if "H" in roles and any(r != "H" for r in roles):
        out.append(Finding("fail", "Generisches H und nummerierte Hn gemischt", M))
    levels = [(i, int(r[1])) for i, r in zip(order, roles) if r != "H"]
    for (i0, a), (i1, b) in zip(levels, levels[1:]):
        e = ctx.facts.elems[i1]
        if b > a + 1:
            out.append(Finding("fail", f"Sprung von H{a} auf H{b}", M, page=e.page, element=ctx.elem_label(i1),
                               evidence=ctx.facts.elem_text(i1, 80)))
        else:
            out.append(Finding("pass", f"H{a} → H{b}", M, page=e.page, element=ctx.elem_label(i1)))
    if not out:
        out.append(Finding("pass", "Nur eine Überschrift", M))
    return out


@check("visual_headings_tagged")
def visual_headings_tagged(ctx: CheckContext, rule) -> list[Finding]:
    body = ctx.body_size()
    ratio = ctx.thresholds["heading_size_ratio"]
    out = []
    for p in ctx.facts.pages:
        for ln in p.lines:
            if ln.invisible or ln.artifact_ratio > 0.5 or len(ln.text) > 120 or sum(c.isalpha() for c in ln.text) < 2:
                continue
            if ln.size < ratio * body:
                continue
            roles = _line_roles(ctx, ln) if ctx.facts.has_struct_tree else []
            ok = any(r in HEADING_ROLES or r in ("Caption", "TH", "Lbl") for r in roles)
            out.append(Finding("pass" if ok else "fail", "als Überschrift getaggt" if ok else
                               f"große Schrift ({ln.size:.1f} pt, Fließtext {body:.1f} pt) nicht als Überschrift getaggt "
                               f"(Rollen: {roles[:3] or 'ungetaggt'})", M_H, page=p.index, evidence=ln.text[:100]))
    if not out:
        out.append(Finding("not_applicable", "Keine visuell hervorgehobenen Zeilen", M_H))
    return out


@check("list_structure_valid")
def list_structure_valid(ctx: CheckContext, rule) -> list[Finding]:
    ls = ctx.elems_with_role("L")
    if not ls:
        return [Finding("not_applicable", "Keine L-Elemente", M)]
    out = []
    for e in ls:
        kids = [ctx.facts.elems[c] for c in e.children]
        probs = [f"unzulässiges Kind {ctx.role(k)}" for k in kids if ctx.role(k) not in ("LI", "L", "Caption")]
        has_lbl = False
        for li in kids:
            if ctx.role(li) != "LI":
                continue
            for c in li.children:
                r = ctx.role(ctx.facts.elems[c])
                if r == "Lbl":
                    has_lbl = True
                elif r not in ("LBody",):
                    probs.append(f"LI enthält {r}")
            if any(k[0] == "mcid" for k in li.kids):
                probs.append("LI enthält Inhalt außerhalb von Lbl/LBody")
        if has_lbl and "ListNumbering" not in e.attrs:
            probs.append("Lbl vorhanden, aber kein ListNumbering-Attribut am L")
        if not kids:
            probs.append("leere Liste")
        out.append(Finding("fail" if probs else "pass", "; ".join(sorted(set(probs))) or
                           f"gültig ({len(kids)} Einträge, ListNumbering={e.attrs.get('ListNumbering')})", M, page=e.page,
                           element=ctx.elem_label(e.idx)))
    return out


@check("visual_lists_tagged")
def visual_lists_tagged(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        lines = [ln for ln in p.lines if not ln.invisible and ln.artifact_ratio <= 0.5]
        # "- text -" (dash-framed fragments, e.g. in table cells) are not list items
        marks = [bool((BULLET_RE.match(ln.text) and not re.search(r"[-–—]\s*$", ln.text)) or ENUM_RE.match(ln.text)) for ln in lines]
        for i, ln in enumerate(lines):
            if not marks[i]:
                continue
            # list items come in runs (allowing one continuation line between items)
            near = [j for j in range(max(0, i - 3), min(len(lines), i + 4)) if j != i and marks[j]]
            if not near:
                continue
            roles = _line_roles(ctx, ln) if ctx.facts.has_struct_tree else []
            if EQ_LABEL_RE.match(ln.text) and ("Formula" in roles or "Caption" in roles):
                continue  # 1.2.0: an equation number "(1) ..." tagged as Formula/Caption is a label, not a list item
            if roles and roles[0] in HEADING_ROLES and ENUM_RE.match(ln.text) and not BULLET_RE.match(ln.text) \
                    and _short_heading(ctx, ln):
                continue  # 1.3.0: a short numbered heading "1. Was ist ein Plagiat?" (PER-08 judges whether it is one)
            ok = any(r in ("LI", "Lbl", "LBody", "L") for r in roles) or any(r == "TOCI" for r in roles)
            out.append(Finding("pass" if ok else "fail", "in LI getaggt" if ok else
                               f"listenartige Zeile nicht als Liste getaggt (Rollen: {roles[:3] or 'ungetaggt'})", M_H,
                               page=p.index, evidence=ln.text[:100]))
    if not out:
        out.append(Finding("not_applicable", "Keine listenartigen Zeilen erkannt", M_H))
    return out


@check("continued_lists")
def continued_lists(ctx: CheckContext, rule) -> list[Finding]:
    ls = [e for e in ctx.elems_with_role("L") if "ContinuedList" in e.attrs or "ContinuedFrom" in e.attrs]
    if not ls:
        return [Finding("not_applicable", "Keine fortgesetzten Listen", M)]
    ids = {e.elem_id: e for e in ctx.elems_with_role("L") if e.elem_id}
    out = []
    for e in ls:
        probs = []
        cl = e.attrs.get("ContinuedList")
        if cl is not None and not isinstance(cl, bool):
            probs.append(f"ContinuedList ist kein Boolean ({cl!r})")
        cf = e.attrs.get("ContinuedFrom")
        if cf is not None:
            if cf not in ids:
                probs.append(f"ContinuedFrom '{cf}' verweist auf keine L mit dieser ID")
            if cl is not True:
                probs.append("ContinuedFrom ohne ContinuedList true")
        out.append(Finding("fail" if probs else "pass", "; ".join(probs) or "gültig", M, page=e.page, element=ctx.elem_label(e.idx)))
    return out


def _rows(ctx: CheckContext, table) -> tuple[list, list[str]]:
    rows, probs = [], []
    for c in table.children:
        ce = ctx.facts.elems[c]
        r = ctx.role(ce)
        if r == "TR":
            rows.append(ce)
        elif r in ("THead", "TBody", "TFoot"):
            for g in ce.children:
                ge = ctx.facts.elems[g]
                if ctx.role(ge) == "TR":
                    rows.append(ge)
                else:
                    probs.append(f"{r} enthält {ctx.role(ge)}")
        elif r != "Caption":
            probs.append(f"Table enthält {r}")
    return rows, probs


def _span(v) -> int:
    try:
        return max(1, int(v))
    except (TypeError, ValueError):
        return 1


@check("table_structure_regular")
def table_structure_regular(ctx: CheckContext, rule) -> list[Finding]:
    tables = ctx.elems_with_role("Table")
    if not tables:
        return [Finding("not_applicable", "Keine Table-Elemente", M)]
    out = []
    for t in tables:
        rows, probs = _rows(ctx, t)
        if not rows:
            probs.append("Tabelle ohne TR")
        occ: dict[tuple[int, int], int] = {}
        widths = []
        for ri, r in enumerate(rows):
            col = 0
            for c in r.children:
                ce = ctx.facts.elems[c]
                if ctx.role(ce) not in ("TH", "TD"):
                    probs.append(f"TR enthält {ctx.role(ce)}")
                    continue
                while (ri, col) in occ:
                    col += 1
                rs, cs = _span(ce.attrs.get("RowSpan")), _span(ce.attrs.get("ColSpan"))
                for dr in range(rs):
                    for dc in range(cs):
                        if (ri + dr, col + dc) in occ:
                            probs.append(f"Zellüberlappung in Zeile {ri + dr + 1}, Spalte {col + dc + 1}")
                        occ[(ri + dr, col + dc)] = c
                        if ri + dr >= len(rows):
                            probs.append(f"RowSpan über das Tabellenende hinaus (Zeile {ri + 1})")
                col += cs
        for ri in range(len(rows)):
            widths.append(sum(1 for (r_, _) in occ if r_ == ri))
        if widths and len(set(widths)) > 1:
            probs.append(f"unregelmäßig: Spaltenzahlen je Zeile {widths}")
        out.append(Finding("fail" if probs else "pass", "; ".join(sorted(set(probs))) or
                           f"regelmäßig ({len(rows)} × {widths[0] if widths else 0})", M, page=t.page, element=ctx.elem_label(t.idx)))
    return out


@check("table_headers_associated")
def table_headers_associated(ctx: CheckContext, rule) -> list[Finding]:
    tables = ctx.elems_with_role("Table")
    if not tables:
        return [Finding("not_applicable", "Keine Table-Elemente", M)]
    out = []
    th_ids = {e.elem_id for e in ctx.elems_with_role("TH") if e.elem_id}
    for t in tables:
        rows, _ = _rows(ctx, t)
        cells = [(ri, ci, ctx.facts.elems[c]) for ri, r in enumerate(rows) for ci, c in enumerate(r.children)]
        ths = [x for x in cells if ctx.role(x[2]) == "TH"]
        tds = [x for x in cells if ctx.role(x[2]) == "TD"]
        if not ths:
            out.append(Finding("fail", "Tabelle ohne Kopfzellen (TH)", M, page=t.page, element=ctx.elem_label(t.idx)))
            continue
        with_headers = [x for x in tds if x[2].attrs.get("Headers")]
        bad_refs = []
        for _, _, td in with_headers:
            refs = td.attrs.get("Headers")
            refs = refs if isinstance(refs, list) else [refs]
            bad_refs.extend(r for r in refs if r not in th_ids)
        scoped = all(x[2].attrs.get("Scope") in ("Row", "Column", "Both") for x in ths)
        simple = all(ri == 0 for ri, _, _ in ths) or all(ci == 0 for _, ci, _ in ths)
        if bad_refs:
            out.append(Finding("fail", f"Headers verweist auf unbekannte TH-IDs {sorted(set(map(str, bad_refs)))[:5]}", M,
                               page=t.page, element=ctx.elem_label(t.idx)))
        elif scoped or (tds and len(with_headers) == len(tds)):
            out.append(Finding("pass", "Kopfzellen über Scope bzw. Headers zugeordnet", M, page=t.page, element=ctx.elem_label(t.idx)))
        elif simple:
            out.append(Finding("pass", "einfache Tabelle (Kopfzellen nur in erster Zeile/Spalte): algorithmisch zuordenbar, "
                               "Scope fehlt", M, page=t.page, element=ctx.elem_label(t.idx)))
        else:
            out.append(Finding("fail", "Kopfzellen ohne Scope/Headers in komplexer Tabelle", M, page=t.page,
                               element=ctx.elem_label(t.idx)))
    return out


@check("formula_alternative")
def formula_alternative(ctx: CheckContext, rule) -> list[Finding]:
    fs = ctx.elems_with_role("Formula")
    if not fs:
        return [Finding("not_applicable", "Keine Formula-Elemente", M)]
    out = []
    for e in fs:
        mathml_child = any(ctx.facts.elems[c].ns and "MathML" in (ctx.facts.elems[c].ns or "") for c in e.children)
        alt = (e.alt or e.actual_text or "").strip()
        ok = bool(alt) or e.has_af_mathml or mathml_child
        out.append(Finding("pass" if ok else "fail", "MathML oder Alternative vorhanden" if ok else "Formula ohne MathML und ohne Alt",
                           M, page=e.page, element=ctx.elem_label(e.idx), evidence=alt[:80] or None))
    return out


@check("math_content_tagged")
def math_content_tagged(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        mg = [g for g in p.glyphs if MATH_FONT_RE.search(g.font) and not g.artifact and g.text.strip()]
        if len(mg) < 3:
            continue
        in_formula = sum(1 for g in mg if "Formula" in ctx.ancestors_roles(ctx.elem_of_mcid(p.index, g.mcid)))
        share = in_formula / len(mg)
        out.append(Finding("pass" if share >= 0.8 else "fail", f"{share:.0%} von {len(mg)} Mathematik-Glyphen in Formula", M_H,
                           page=p.index, evidence=", ".join(sorted({g.font for g in mg})[:3])))
    if not out:
        out.append(Finding("not_applicable", "Keine Mathematik-Schriften erkannt", M_H))
    return out


# --- ADR-0017: a Table element must hold a data table, not a chart ---------------------------------------------------
def _area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _inter(a, b) -> float:
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


@check("tables_plausible")
def tables_plausible(ctx: CheckContext, rule) -> list[Finding]:
    """A Table that lies inside a Figure, or whose cells are mostly empty, is most likely a chart or a layout grid read
    as a table (e.g. gridlines and bars of a bar chart): a screen reader announces rows and columns that do not exist."""
    tables = ctx.elems_with_role("Table")
    if not tables:
        return [Finding("not_applicable", "Keine Table-Elemente", M)]
    figs = []
    for f in ctx.elems_with_role("Figure"):
        bb = ctx.facts.elem_bbox(f.idx)
        attr = f.attrs.get("BBox")
        if bb is None and isinstance(attr, (list, tuple)) and len(attr) == 4 and f.page is not None:
            bb = (f.page, tuple(float(x) for x in attr))
        if bb is not None:
            figs.append(bb)
    out = []
    for t in tables:
        rows, _ = _rows(ctx, t)
        cells = [c for r in rows for c in r.children if ctx.role(ctx.facts.elems[c]) in ("TH", "TD")]
        empty = sum(1 for c in cells if not ctx.facts.elem_text(c, 200).strip())
        share = empty / len(cells) if cells else 0.0
        tb = ctx.facts.elem_bbox(t.idx)
        in_fig = tb is not None and any(pg == tb[0] and _area(tb[1]) > 0 and _inter(tb[1], fb) >= 0.5 * _area(tb[1])
                                        for pg, fb in figs)
        problems = []
        if in_fig:
            problems.append("liegt in einer Abbildung (Diagramm als Tabelle getaggt?)")
        if len(cells) >= 12 and share >= 0.7:
            problems.append(f"{empty} von {len(cells)} Zellen leer ({share:.0%})")
        out.append(Finding("fail" if problems else "pass",
                           "; ".join(problems) if problems else f"{len(cells)} Zellen, {empty} leer",
                           M, page=tb[0] if tb else t.page, element=ctx.path_of(t.idx),
                           evidence=ctx.facts.elem_text(t.idx, 120) or None))
    return out
