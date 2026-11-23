"""Testeingaben je semantischer Aufgabe: nur die für die Regel nötigen Daten (Ausschnitt, Kontext, Tag, Text)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from pdfeval.checks.base import CheckContext, is_placeholder_alt
from pdfeval.checks.text import ABBR, ROMAN, _runs

PAGE_SCALE = 1.2
CROP_SCALE = 2.0


@dataclass
class Item:
    item_id: str
    page: Optional[int]
    element: Optional[str]
    data: str  # untrusted PDF-derived text (fenced in the prompt)
    images: list[bytes] = field(default_factory=list)
    context_note: str = ""  # trusted description of what the data is
    # deterministic verdict (rubric score, reason) when the data alone decides the item; set only where the rubric
    # names the case explicitly, so no model call is needed (scoring.yaml semantic.prefilter)
    prefilter: Optional[tuple[int, str]] = None


# a heading that is only a number ("3.2", "IV.", "1)"): rubric OPE-06-S1 level 0 names exactly this case
NUMBER_ONLY = re.compile(r"^\s*(?:(?:\d+[.)]?|(?:[IVXLC]{1,5}|[ivxlc]{1,5})[.)])\s*)+$")  # roman only with "." or ")"
PLACEHOLDER_ALT_REASON = ("deterministisch: Platzhalter-Alternativtext (leer, Dateiname, 'Bild' o. Ä.) = Rubrikstufe 0, "
                          "ohne Modellaufruf")


Builder = Callable[[CheckContext, dict], list[Item]]
BUILDERS: dict[str, Builder] = {}


def builder(task: str):
    def deco(fn: Builder) -> Builder:
        BUILDERS[task] = fn
        return fn
    return deco


def _clip(text: str, n: int) -> str:
    """Kürzt Eingabedaten sichtbar: das Modell soll die Kürzung nicht als Mangel des PDFs bewerten."""
    if len(text) <= n:
        return text
    return (text[:n] + f"\n[… vom Prüfwerkzeug gekürzt: {n} von {len(text)} Zeichen gezeigt. "
            "Das fehlende Ende ist KEIN Mangel des Dokuments und darf nicht bewertet werden.]")


def _et(ctx: CheckContext, idx: int, n: int) -> str:
    """Elementtext, bei Kürzung mit sichtbarer Markierung (sonst hält das Modell Absätze für Fragmente)."""
    full = ctx.facts.elem_text(idx, n + 400)
    if len(full) <= n:
        return full
    return full[:n] + f" […gekürzt, Element hat ≥{len(full)} Zeichen]"


def _page_png(ctx: CheckContext, pi: int) -> bytes:
    return ctx.renderer.png(pi, scale=PAGE_SCALE, max_px=1400)


def _crop(ctx: CheckContext, pi: int, bbox, pad: float = 12.0) -> bytes:
    return ctx.renderer.png(pi, scale=CROP_SCALE, bbox=bbox, page_height=ctx.facts.pages[pi].height, pad=pad, max_px=1200)


def _neighbour_text(ctx: CheckContext, idx: int, chars: int = 400) -> str:
    order = [i for i in ctx.facts.doc_order() if ctx.role(ctx.facts.elems[i]) in
             ("P", "H1", "H2", "H3", "H4", "H5", "H6", "Caption", "LBody", "Figure")]
    if idx not in order:
        return ""
    k = order.index(idx)
    before = " ".join(_et(ctx, i, 300) for i in order[max(0, k - 2):k] if ctx.role(ctx.facts.elems[i]) != "Figure")
    after = " ".join(_et(ctx, i, 300) for i in order[k + 1:k + 3] if ctx.role(ctx.facts.elems[i]) != "Figure")
    return f"[davor] {before[-chars:]}\n[danach] {after[:chars]}"


def _caption_of(ctx: CheckContext, idx: int) -> str:
    e = ctx.facts.elems[idx]
    cands = [c for c in e.children if ctx.role(ctx.facts.elems[c]) == "Caption"]
    if not cands and e.parent is not None:
        sib = ctx.facts.elems[e.parent].children
        cands = [c for c in sib if ctx.role(ctx.facts.elems[c]) == "Caption"]
    return _et(ctx, cands[0], 300) if cands else ""


def _figures(ctx: CheckContext, with_alt: bool) -> list:
    out = []
    for e in ctx.elems_with_role("Figure"):
        alt = (e.alt or e.actual_text or "").strip()
        if with_alt and not alt:
            continue
        loc = ctx.facts.elem_bbox(e.idx)
        out.append((e, alt, loc))
    return out


@builder("alt_meaningful")
def alt_meaningful(ctx, params) -> list[Item]:
    items = []
    for e, alt, loc in _figures(ctx, True):
        imgs = [_crop(ctx, loc[0], loc[1])] if loc else []
        items.append(Item(f"fig#{e.idx}", loc[0] if loc else e.page, ctx.elem_label(e.idx), f"Alternativtext: {alt}", imgs,
                          "Bild: Ausschnitt der Abbildung (falls verfügbar). Daten: der hinterlegte Alternativtext.",
                          prefilter=(0, PLACEHOLDER_ALT_REASON) if is_placeholder_alt(alt) else None))
    return items


@builder("alt_equivalence")
def alt_equivalence(ctx, params) -> list[Item]:
    items = []
    for e, alt, loc in _figures(ctx, True):
        imgs = [_crop(ctx, loc[0], loc[1])] if loc else []
        items.append(Item(f"fig#{e.idx}", loc[0] if loc else e.page, ctx.elem_label(e.idx),
                          f"Alternativtext: {alt}\nBildunterschrift: {_caption_of(ctx, e.idx) or '(keine)'}\nKontext:\n{_neighbour_text(ctx, e.idx)}",
                          imgs, "Bild: Ausschnitt der Abbildung. Daten: Alternativtext, Unterschrift, umgebender Text.",
                          prefilter=(0, PLACEHOLDER_ALT_REASON) if is_placeholder_alt(alt) else None))
    return items


def _ocr_text_over(ctx: CheckContext, page, bbox) -> str:
    """Text of invisible (render mode 3) lines inside ``bbox`` that are tagged (have a structure element)."""
    from pdfeval.checks.content import _line_roles
    x0, y0, x1, y1 = bbox
    out = []
    for ln in page.lines:
        if not ln.invisible:
            continue
        cx, cy = (ln.bbox[0] + ln.bbox[2]) / 2, (ln.bbox[1] + ln.bbox[3]) / 2
        if x0 <= cx <= x1 and y0 <= cy <= y1 and _line_roles(ctx, ln):
            out.append(ln.text)
    return " ".join(out).strip()


@builder("decorative_classification")
def decorative_classification(ctx, params) -> list[Item]:
    items = []
    for p in ctx.facts.pages:
        area = p.width * p.height
        for k, x in enumerate(p.paints):
            if x.kind == "image" and x.artifact and (x.bbox[2] - x.bbox[0]) * (x.bbox[3] - x.bbox[1]) > 0.002 * area:
                ocr = _ocr_text_over(ctx, p, x.bbox)  # 1.1.0: scanned page whose text is a tagged OCR layer
                data = "Aktuelle Einstufung: Artefakt (dekorativ, für AT verborgen)"
                note = "Bild: als Artefakt markiertes Bild."
                if ocr:
                    data += ("\nÜber dem Bild liegt eine unsichtbare, getaggte OCR-Textschicht, die Screenreader vorlesen:\n"
                             + _clip(ocr, 1500))
                    note += (" Daten: der getaggte OCR-Text über dem Bild. Ein Scan-Seitenbild ist richtig als Artefakt "
                             "eingestuft, wenn seine Information als Text zugänglich ist; bewerte, ob Information fehlt.")
                items.append(Item(f"artifact-img p{p.index}#{k}", p.index, None, data, [_crop(ctx, p.index, x.bbox)], note))
    for e, alt, loc in _figures(ctx, False):
        if loc:
            items.append(Item(f"fig#{e.idx}", loc[0], ctx.elem_label(e.idx),
                              f"Aktuelle Einstufung: informative Abbildung (Figure), Alternativtext: {alt or '(keiner)'}",
                              [_crop(ctx, loc[0], loc[1])], "Bild: als Figure getaggtes Bild."))
    return items


@builder("caption_association")
def caption_association(ctx, params) -> list[Item]:
    items = []
    for c in ctx.elems_with_role("Caption"):
        par = ctx.facts.elems[c.parent] if c.parent is not None else None
        target = None
        if par is not None and ctx.role(par) in ("Figure", "Table", "Formula"):
            target = par.idx
        elif par is not None:
            sib = par.children
            pos = sib.index(c.idx)
            for j in (pos - 1, pos + 1):
                if 0 <= j < len(sib) and ctx.role(ctx.facts.elems[sib[j]]) in ("Figure", "Table", "Formula"):
                    target = sib[j]
                    break
        if target is None:
            continue
        lc, lt = ctx.facts.elem_bbox(c.idx), ctx.facts.elem_bbox(target)
        imgs = []
        if lc and lt and lc[0] == lt[0]:
            b = (min(lc[1][0], lt[1][0]), min(lc[1][1], lt[1][1]), max(lc[1][2], lt[1][2]), max(lc[1][3], lt[1][3]))
            imgs = [_crop(ctx, lc[0], b)]
        items.append(Item(f"caption#{c.idx}", lc[0] if lc else c.page, ctx.elem_label(c.idx),
                          f"Unterschrift: {_et(ctx, c.idx, 300)}\nZugeordnetes Element: {ctx.role(ctx.facts.elems[target])}",
                          imgs, "Bild: Bereich mit zugeordnetem Element und Unterschrift."))
    return items


OUTLINE_GROUPS = ("Document", "Part", "Art", "Sect", "Div", "Aside", "DocumentFragment")
OUTLINE_HEADINGS = ("H", "H1", "H2", "H3", "H4", "H5", "H6", "Title")
# shown with their text start, not expanded: a list, table or figure is one block of the grouping
OUTLINE_SUMMARIZED = ("L", "Table", "Figure", "TOC")
# content blocks (since PER-07-S1 1.1.0): without them the model saw only containers and judged paragraphs as missing
# (01030000000066: Document > P · L · P · Div/Sect/Figure · P · Note · Note · P was shown as "Document > L > Div > Sect > Figure")
OUTLINE_BLOCKS = ("P", "BlockQuote", "Note", "Caption", "Code", "Formula", "Form", "Index", "Bibliography", "Lbl")
OUTLINE_RUN_MAX = 3  # a longer run of sibling blocks with the same role is shortened to its first two and a count


def _outline(ctx: CheckContext, max_lines: int = 120) -> str:
    """Gliederung des Strukturbaums: Gruppierungen, Überschriften, Inhaltsblöcke mit Textanfang; Listen, Tabellen und
    Abbildungen als ein Block. Kürzungen sind sichtbar markiert, damit das Modell sie nicht als Mangel bewertet."""
    lines: list[str] = []
    omitted = 0

    def emit(line: str) -> None:
        nonlocal omitted
        if len(lines) < max_lines:
            lines.append(line)
        else:
            omitted += 1

    def label(i: int, r: str) -> str:
        e = ctx.facts.elems[i]
        if r in OUTLINE_GROUPS:
            return r
        if r == "L":
            n = sum(1 for c in e.children if ctx.role(ctx.facts.elems[c]) == "LI")
            return f"L ({n} Einträge): {_et(ctx, i, 60)}"
        if r == "Figure" and not ctx.facts.elem_text(i, 1).strip():
            a = (e.alt or "").strip()
            if not a:
                return "Figure (ohne Text und Alt)"
            return f"Figure (Alt: {a[:50]}{f' […gekürzt, Alt hat {len(a)} Zeichen]' if len(a) > 50 else ''})"
        return f"{r} {_et(ctx, i, 70 if r in OUTLINE_HEADINGS else 50)}"

    def rec(i: int, d: int) -> None:
        if d > 12:
            return
        e = ctx.facts.elems[i]
        r = ctx.role(e)
        shown = r in OUTLINE_GROUPS or r in OUTLINE_HEADINGS or r in OUTLINE_SUMMARIZED or r in OUTLINE_BLOCKS
        if shown:
            emit("  " * d + label(i, r))
        if r in OUTLINE_SUMMARIZED or (r in OUTLINE_BLOCKS and r != "BlockQuote"):
            return  # the content of a list, table, figure or paragraph is not part of the grouping
        kids(e.children, d + 1 if shown else d)

    def kids(children: list[int], d: int) -> None:
        k = 0
        while k < len(children):
            r = ctx.role(ctx.facts.elems[children[k]])
            j = k
            while j < len(children) and ctx.role(ctx.facts.elems[children[j]]) == r:
                j += 1
            if r in OUTLINE_BLOCKS and r != "BlockQuote" and j - k > OUTLINE_RUN_MAX:
                for c in children[k:k + 2]:
                    rec(c, d)
                emit("  " * d + f"[… {j - k - 2} weitere {r} in Folge]")
            else:
                for c in children[k:j]:
                    rec(c, d)
            k = j

    kids(ctx.facts.root_kids, 0)
    if omitted:
        lines.append(f"[… vom Prüfwerkzeug gekürzt: {omitted} weitere Zeilen der Gliederung nicht gezeigt. "
                     "Das ist KEIN Mangel des Dokuments und darf nicht bewertet werden.]")
    return "\n".join(lines)


@builder("grouping")
def grouping(ctx, params) -> list[Item]:
    n = sum(1 for e in ctx.facts.elems if ctx.role(e) in ("Sect", "Part", "Div", "Aside", "Art", "H1", "H2", "H3", "H4", "H5", "H6"))
    if n < 2:
        return []
    return [Item("document", 0, None, _outline(ctx), [_page_png(ctx, 0)],
                 "Bild: erste Seite. Daten: Gliederung des Strukturbaums in Lesereihenfolge – Gruppierungen, "
                 "Überschriften und Inhaltsblöcke (P, Note, Caption …) mit Textanfang; Listen, Tabellen und Abbildungen "
                 "je als ein Block. Einrückung = Verschachtelung.")]


def _pages_with(ctx: CheckContext, roles: set[str]) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    for i in ctx.facts.doc_order():
        e = ctx.facts.elems[i]
        if ctx.role(e) in roles:
            pages = ctx.facts.elem_pages(i)
            if pages:
                out.setdefault(pages[0], []).append(i)
    return out


# ADR-0026: PER-08-S1 1.3.0 / PER-10-S1 1.1.0 – Inhaltsverzeichnis-Seiten (01030000000016: Einträge als fehlende
# Überschriften und fehlende Absätze bewertet)
TOC_HINT = ("Ein Inhaltsverzeichnis (Kapiteltitel mit Seitenzahlen) gliedert nicht diese Seite: seine Einträge sind keine Überschriften und keine Absätze und fehlen nicht, wenn sie nicht als Überschrift oder P getaggt sind.")


def _column_bounds(p) -> list[tuple[float, float]]:
    """ADR-0026: Spalten des Satzspiegels einer Seite aus den Textzeilen (Zeilen unter 60 % der Seitenbreite): eine
    Lücke von mindestens 6 pt, die keine dieser Zeilen überdeckt, trennt zwei Spalten. Weniger als 6 Zeilen: eine
    Spalte."""
    W = p.width
    lines = [l for l in p.lines if l.text.strip() and l.artifact_ratio <= 0.5 and (l.bbox[2] - l.bbox[0]) < 0.6 * W]
    if len(lines) < 6 or W <= 0:
        return [(0.0, W)]
    lo, hi = max(0, int(min(l.bbox[0] for l in lines))), min(int(W), int(max(l.bbox[2] for l in lines)) + 1)
    cov = [0] * (hi - lo + 1)
    for l in lines:
        for x in range(max(lo, int(l.bbox[0])), min(hi, int(l.bbox[2]) + 1)):
            cov[x - lo] += 1
    cuts, start = [], None
    for i, c in enumerate(cov + [1]):
        if c == 0 and start is None:
            start = i
        elif c != 0 and start is not None:
            if i - start >= 6:
                cuts.append(lo + (start + i) / 2)
            start = None
    edges = [0.0] + cuts + [W]
    cols = [(a, b) for a, b in zip(edges, edges[1:])]
    # a column needs at least 3 lines (a single indented line is no column)
    keep = [c for c in cols if sum(1 for l in lines if c[0] <= (l.bbox[0] + l.bbox[2]) / 2 < c[1]) >= 3]
    return keep if len(keep) > 1 else [(0.0, W)]


@builder("heading_levels")
def heading_levels(ctx, params) -> list[Item]:
    items = []
    hroles = {"H1", "H2", "H3", "H4", "H5", "H6", "H", "Title"}
    pages = _pages_with(ctx, hroles)
    for pi, idxs in sorted(pages.items()):
        # Kontext: die letzte Überschrift jeder Ebene vor dieser Seite – sonst fehlt z. B. „2 Results“ (S. 1)
        # für „2.1 Procedure“ (S. 2), und das Modell bemängelt eine fehlende Elternebene (erster uniGPT-Lauf).
        last: dict[str, str] = {}
        for qi, qidxs in sorted(pages.items()):
            if qi >= pi:
                break
            for i in qidxs:
                last[ctx.role(ctx.facts.elems[i])] = f"{_et(ctx, i, 80)} (S. {qi + 1})"
        prev = "; ".join(f"{r}: {t}" for r, t in sorted(last.items())) or "(keine)"
        lst = "\n".join(f"{ctx.role(ctx.facts.elems[i])}: {_et(ctx, i, 100)}" for i in idxs)
        items.append(Item(f"page {pi + 1}", pi, None, f"Kontext – letzte Überschrift je Ebene auf früheren Seiten: {prev}\n"
                          f"Getaggte Überschriften dieser Seite:\n{lst}", [_page_png(ctx, pi)],
                          "Bild: Seite. Daten: getaggte Überschriften dieser Seite mit Ebene, plus Kontext früherer Seiten "
                          "(nur Kontext, nicht bewerten). " + TOC_HINT))
    return items


@builder("reading_order")
def reading_order(ctx, params) -> list[Item]:
    items = []
    for pi, idxs in sorted(_pages_with(ctx, {"P", "H1", "H2", "H3", "H4", "H5", "H6", "LBody", "Caption", "TD", "TH", "Title"}).items()):
        seq = [f"{k + 1}. [{ctx.role(ctx.facts.elems[i])}] {_et(ctx, i, 110)}" for k, i in enumerate(idxs[:40])]
        items.append(Item(f"page {pi + 1}", pi, None, "\n".join(seq), [_page_png(ctx, pi)],
                          "Bild: Seite. Daten: Textblöcke in der Reihenfolge des Strukturbaums."))
    return items


@builder("paragraphs")
def paragraphs(ctx, params) -> list[Item]:
    return [Item(f"page {pi + 1}", pi, None, "\n".join(f"P{k + 1}: {_et(ctx, i, 160)}" for k, i in enumerate(idxs[:30])),
                 [_page_png(ctx, pi)], "Bild: Seite. Daten: Texte der P-Elemente dieser Seite; lange Absätze sind vom Prüfwerkzeug gekürzt und mit […gekürzt] markiert – die Kürzung ist kein Mangel. " + TOC_HINT)
            for pi, idxs in sorted(_pages_with(ctx, {"P"}).items())]


@builder("lists")
def lists(ctx, params) -> list[Item]:
    items = []
    for pi, idxs in sorted(_pages_with(ctx, {"L"}).items()):
        txt = []
        for i in idxs:
            txt.append(f"L (ListNumbering={ctx.facts.elems[i].attrs.get('ListNumbering')}):")
            for c in ctx.facts.elems[i].children:
                txt.append("  - " + _et(ctx, c, 100))
        items.append(Item(f"page {pi + 1}", pi, None, "\n".join(txt[:60]), [_page_png(ctx, pi)],
                          "Bild: Seite. Daten: getaggte Listen der Seite."))
    return items


def _cell_attrs(ce) -> str:
    """Tabellenattribute einer TH/TD-Zelle für das Modell (PER-13-S1 1.1.0): Scope, ID, Headers, RowSpan, ColSpan."""
    a = ce.attrs
    parts = []
    if a.get("Scope"):
        parts.append(f"Scope={a['Scope']}")
    if ce.elem_id:
        parts.append(f"ID={ce.elem_id}")
    h = a.get("Headers")
    if h:
        parts.append("Headers=" + ",".join(map(str, h if isinstance(h, list) else [h])))
    for k in ("RowSpan", "ColSpan"):
        v = a.get(k)
        if v not in (None, 1, "1"):
            parts.append(f"{k}={v}")
    return f"({'; '.join(parts)})" if parts else ""


@builder("table_headers")
def table_headers(ctx, params) -> list[Item]:
    from pdfeval.checks.content import _rows
    items = []
    for t in ctx.elems_with_role("Table"):
        rows, _ = _rows(ctx, t)
        grid = []
        for r in rows[:15]:
            cells = []
            for c in r.children[:10]:
                ce = ctx.facts.elems[c]
                cells.append(f"{ctx.role(ce)}{_cell_attrs(ce)}: {_et(ctx, c, 30)}")
            grid.append(" | ".join(cells))
        loc = ctx.facts.elem_bbox(t.idx)
        items.append(Item(f"table#{t.idx}", loc[0] if loc else t.page, ctx.elem_label(t.idx), "\n".join(grid),
                          [_crop(ctx, loc[0], loc[1])] if loc else [],
                          "Bild: Tabelle. Daten: getaggtes Raster, je Zeile die Zellen mit Typ und Attributen (Scope, ID, "
                          "Headers = IDs der zugeordneten Kopfzellen, RowSpan/ColSpan), dann Text. Fehlende Attribute "
                          "wurden nicht gesetzt."))
    return items


TABLE_CAPTION = re.compile(r"^\s*(table|tab\.?|tabelle)\s*\d+", re.I)
LIST_MARKER = re.compile(r"^(?:[•·▪◦\-–*]|\(?[0-9]{1,3}[.)]?|\(?[a-zA-Z][.)]|[ivxIVX]{1,4}[.)])$")
GRID_SHORT_SEGMENT = 30  # characters
PAGES_PER_ITEM = 4


def _grid_bands(ctx: CheckContext, page) -> list[str]:
    """Text bands of a page in which >= 2 text segments stand side by side (gap > 1.2 x font size) outside any
    Table element: the visible signature of a table whose cells are not tagged. Invisible OCR text counts, artifacts
    do not. Own method of pdfeval (glyph geometry + structure tree); it only selects pages for the model."""
    glyphs = []
    for g in page.glyphs:
        if not g.text.strip() or g.artifact:
            continue
        owner = ctx.elem_of_mcid(page.index, g.mcid)
        if owner is not None and "Table" in ctx.ancestors_roles(owner):
            continue
        glyphs.append(g)
    bands: list[list] = []
    for g in sorted(glyphs, key=lambda g: -(g.bbox[1] + g.bbox[3]) / 2):
        cy = (g.bbox[1] + g.bbox[3]) / 2
        band = next((b for b in bands if abs(b[0] - cy) <= max(2.0, 0.3 * g.size)), None)
        if band is None:
            bands.append([cy, [g]])
        else:
            band[1].append(g)
    out = []
    for _, gs in bands:
        gs.sort(key=lambda g: g.bbox[0])
        segs, cur = [], [gs[0]]
        for a, b in zip(gs, gs[1:]):
            if b.bbox[0] - a.bbox[2] > 1.2 * max(b.size, 6.0):
                segs.append(cur)
                cur = []
            cur.append(b)
        segs.append(cur)
        texts = ["".join((" " if k and sg[k].bbox[0] - sg[k - 1].bbox[2] > 0.15 * max(sg[k].size, 1.0) else "") + x.text
                         for k, x in enumerate(sg)).strip() for sg in segs]
        if texts and LIST_MARKER.match(texts[0]):
            texts = texts[1:]  # "1." / "•" before an item is no column
        # two columns of running text are no grid: at least one short segment (a cell, a number, a label)
        if len(texts) >= 2 and min(len(t) for t in texts) <= GRID_SHORT_SEGMENT:
            out.append(" | ".join(texts))
    return out


@builder("tables_tagged")
def tables_tagged(ctx, params) -> list[Item]:
    """Pages that show table-like text outside Table elements (>= 3 bands) or a table caption: are all visible data
    tables tagged? Pages are ranked by the number of such bands and bundled, PAGES_PER_ITEM per item, so that the
    small quick sample still sees the most suspicious pages. Grids that are fully tagged are left to PER-13-S1."""
    tables_on: dict[int, list] = {}
    for t in ctx.elems_with_role("Table"):
        pages = ctx.facts.elem_pages(t.idx)
        if pages:
            tables_on.setdefault(pages[0], []).append(t)
    cands = []
    for p in ctx.facts.pages:
        bands = _grid_bands(ctx, p)
        caption = [l.text for l in p.lines if TABLE_CAPTION.match(l.text or "")]
        if len(bands) >= 3 or caption:
            cands.append((len(bands), p.index, bands, caption))
    cands.sort(key=lambda c: (-c[0], c[1]))
    items = []
    for k in range(0, len(cands), PAGES_PER_ITEM):
        group = sorted(cands[k:k + PAGES_PER_ITEM], key=lambda c: c[1])
        parts = []
        for nb, pi, bands, caption in group:
            tagged = tables_on.get(pi, [])
            desc = "".join(f"\n  - Table, Beginn: {_et(ctx, t.children[0], 70) if t.children else ''}" for t in tagged[:6])
            parts.append(f"Seite {pi + 1}: als Table getaggt: {len(tagged)}{desc}\n"
                         f"  Beschriftungen 'Table/Tabelle N': {'; '.join(c[:60] for c in caption[:6]) or '(keine)'}\n"
                         f"  Zeilen mit nebeneinanderstehendem Text außerhalb von Table ({nb}, Auszug):\n" +
                         "\n".join("    " + b[:120] for b in bands[:15]))
        pages = [c[1] for c in group]
        items.append(Item("pages " + ",".join(str(pi + 1) for pi in pages), pages[0], None, _clip("\n\n".join(parts), 6000),
                          [_page_png(ctx, pi) for pi in pages],
                          f"Bilder: die Seiten {', '.join(str(pi + 1) for pi in pages)} in dieser Reihenfolge. Daten: je Seite "
                          "Zahl und Beginn der als Table getaggten Tabellen sowie Textzeilen, deren Teile nebeneinander "
                          "stehen, aber zu keinem Table-Element gehören (Kandidaten, nicht zwingend Tabellen). Bewerte "
                          "alle gezeigten Seiten zusammen."))
    return items


@builder("formula")
def formula(ctx, params) -> list[Item]:
    items = []
    for e in ctx.elems_with_role("Formula"):
        alt = (e.alt or e.actual_text or "").strip()
        if not alt:
            continue
        loc = ctx.facts.elem_bbox(e.idx)
        items.append(Item(f"formula#{e.idx}", loc[0] if loc else e.page, ctx.elem_label(e.idx), f"Alternative: {alt}",
                          [_crop(ctx, loc[0], loc[1])] if loc else [], "Bild: Formel. Daten: Alternative."))
    return items


SENSORY = re.compile(r"\b(left|right|above|below|top|bottom|red|green|blue|yellow|orange|round|square|circle|triangle|links|rechts|"
                     r"oben|unten|rot|grün|blau|gelb|rund|eckig|kreis|dreieck|farbig|colou?red)\b", re.I)
INSTR = re.compile(r"\b(click|press|select|see|refer|use|tap|choose|klick|drück|wähl|siehe|beachte|verwende|tippe|nutzen)", re.I)


def _sentences(ctx: CheckContext) -> list[tuple[int, str]]:
    out = []
    for p in ctx.facts.pages:
        text = " ".join(l.text for l in p.lines if l.artifact_ratio <= 0.5 and not l.invisible)
        for s in re.split(r"(?<=[.!?])\s+", text):
            if 15 <= len(s) <= 400:
                out.append((p.index, s))
    return out


@builder("sensory")
def sensory(ctx, params) -> list[Item]:
    return [Item(f"p{pi + 1}:{k}", pi, None, f"Satz: {s}", [_page_png(ctx, pi)], "Bild: Seite. Daten: Satz mit Positions-/Farb-/Formbezug.")
            for k, (pi, s) in enumerate(_sentences(ctx)) if SENSORY.search(s) and INSTR.search(s)]


@builder("input_purpose")
def input_purpose(ctx, params) -> list[Item]:
    items = []
    for f in ctx.facts.fields:
        if f.ft not in ("Tx", "Ch") or not (f.tu or "").strip() or not f.widgets:
            continue
        pi, ai = f.widgets[0]
        rect = ctx.facts.pages[pi].annots[ai].rect if ai < len(ctx.facts.pages[pi].annots) else None
        items.append(Item(f"field {f.name}", pi, None, f"Feldname: {f.name}\n/TU: {f.tu}\nTyp: {f.ft}",
                          [_crop(ctx, pi, rect, pad=60)] if rect else [], "Bild: Feld mit Umgebung. Daten: Name, Beschreibung, Typ."))
    return items


@builder("form_labels")
def form_labels(ctx, params) -> list[Item]:
    items = input_purpose(ctx, params)
    for f in ctx.facts.fields:
        if f.ft == "Btn" and (f.tu or "").strip() and f.widgets:
            pi, ai = f.widgets[0]
            rect = ctx.facts.pages[pi].annots[ai].rect
            items.append(Item(f"field {f.name}", pi, None, f"Feldname: {f.name}\n/TU: {f.tu}\nTyp: Schaltfläche/Checkbox, Pflicht: {bool(f.flags & 2)}",
                              [_crop(ctx, pi, rect, pad=60)], "Bild: Feld mit Umgebung. Daten: Label."))
    return items


@builder("color_meaning")
def color_meaning(ctx, params) -> list[Item]:
    from collections import Counter
    glyphs = [g for p in ctx.facts.pages for g in p.glyphs if g.text.strip() and not g.artifact and g.render_mode not in (3, 7)]
    if not glyphs:
        return []
    body = Counter(g.color for g in glyphs).most_common(1)[0][0]
    items = []
    for p in ctx.facts.pages:
        for k, r in enumerate(_runs(p)):
            g0 = r[0]
            if g0.color is None or body is None or g0.artifact or max(abs(a - b) for a, b in zip(g0.color, body)) < 0.15:
                continue
            text = "".join(g.text for g in r)
            if sum(c.isalpha() for c in text) < 2:
                continue
            bb = (min(g.bbox[0] for g in r) - 60, min(g.bbox[1] for g in r) - 20, max(g.bbox[2] for g in r) + 60, max(g.bbox[3] for g in r) + 20)
            items.append(Item(f"p{p.index + 1} run{k}", p.index, None, f"Farbig abgesetzter Text: {text[:120]}", [_crop(ctx, p.index, bb)],
                              "Bild: Umgebung des farbigen Texts."))
    for e, alt, loc in _figures(ctx, False):
        if loc:
            items.append(Item(f"fig#{e.idx}", loc[0], ctx.elem_label(e.idx), f"Abbildung, Alternativtext: {alt or '(keiner)'}",
                              [_crop(ctx, loc[0], loc[1])], "Bild: Abbildung (z. B. Diagramm mit Farblegende)."))
    return items


def _figures_on_page(ctx: CheckContext, page) -> list[str]:
    """Getaggte Abbildungen und Formeln einer Seite mit Lage (Prozent der Seite, von oben links) und Alt-Anfang
    (PER-19-S1 1.1.0; Formeln seit 1.2.0: eine aus Pfaden gezeichnete Gleichung hat keinen extrahierbaren Text, ihre
    Wiedergabe ist der Alt/MathML des Formula-Elements)."""
    out = []
    for i, e in enumerate(ctx.facts.elems):
        role = ctx.role(e)
        if role not in ("Figure", "Formula"):
            continue
        b = ctx.facts.elem_bbox(i)
        if not b or b[0] != page.index or not page.width or not page.height:
            continue
        x0, y0, x1, y1 = b[1]
        pos = (f"x {max(0, round(100 * x0 / page.width))}–{min(100, round(100 * x1 / page.width))} %, "
               f"y {max(0, round(100 * (1 - y1 / page.height)))}–{min(100, round(100 * (1 - y0 / page.height)))} % von oben")
        a = " ".join((e.alt or e.actual_text or "").split())
        alt = (f"Alt: {a[:160]}{f' […gekürzt, Alt hat {len(a)} Zeichen]' if len(a) > 160 else ''}" if a
               else "OHNE Alt/ActualText")
        out.append(f"- {'Formel' if role == 'Formula' else 'Abbildung'} ({pos}); {alt}")
    return out


def _struck_marked(ctx, page: int, line) -> bool:
    """ADR-0025: der überwiegende Teil der Zeichen der Zeile (gewichtet über die Textlänge ihrer MCIDs) gehört zu einem
    Strukturelement, das selbst oder über einen Vorfahren das Layout-Attribut TextDecorationType LineThrough trägt."""
    mcids = sorted({m for m in line.mcids if m is not None})
    if not mcids:
        return False
    texts = ctx.cache.setdefault(("mcid_text", page), ctx.facts.pages[page].mcid_text())
    hit = total = 0
    for m in mcids:
        n = max(1, len((texts.get(m) or "").strip()))
        total += n
        idx, guard = ctx.elem_of_mcid(page, m), 0
        while idx is not None and guard < 50:
            e = ctx.facts.elems[idx]
            if e.attrs.get("TextDecorationType") == "LineThrough":
                hit += n
                break
            idx, guard = e.parent, guard + 1
    return hit > total / 2


def _page_text_marked(ctx, p) -> str:
    """Text der Seite; im Bild durchgestrichene Zeilen (eigene Erkennung, ADR-0023) mit Vermerk, ob das PDF sie als
    gestrichen auszeichnet (ADR-0025)."""
    try:
        from pdfeval.checks.text import _struck_lines
        struck = _struck_lines(ctx, p.index)
    except Exception:  # noqa: BLE001 - ohne Erkennung bleibt der Text unmarkiert
        struck = set()
    out = []
    for i, l in enumerate(p.lines):
        if i in struck:
            tag = ("im PDF als gestrichen gekennzeichnet" if _struck_marked(ctx, p.index, l)
                   else "im PDF NICHT als gestrichen gekennzeichnet")
            out.append(f"[im Bild durchgestrichen; {tag}] {l.text}")
        else:
            out.append(l.text)
    return "\n".join(out)


@builder("text_image")
def text_image(ctx, params) -> list[Item]:
    items = []
    for p in ctx.facts.pages:
        if sum(len(l.text) for l in p.lines) < 100:
            continue
        data = _clip(_page_text_marked(ctx, p), 4000)
        figs = _figures_on_page(ctx, p)
        if figs:
            data += "\n\nGetaggte Abbildungen und Formeln dieser Seite:\n" + "\n".join(figs[:12])
        items.append(Item(f"page {p.index + 1}", p.index, None, data, [_page_png(ctx, p.index)],
                          "Bild: Seite. Daten: extrahierter Text der Seite (inkl. unsichtbarer OCR-Schicht), danach die "
                          "getaggten Abbildungen und Formeln mit Lage und Alternativtext. Abgedeckt, also NICHT als "
                          "fehlend werten: eine getaggte Formel MIT Alternativtext (ihre Zeichen sind oft nur gezeichnet "
                          "und deshalb nicht extrahierbar); "
                          "Text, der als Teil einer Grafik in einer getaggten Abbildung MIT Alternativtext steht "
                          "(Diagramm- und Achsenbeschriftungen, Legenden, Logos, Text in Fotos oder Schaubildern); die "
                          "Qualität des Alternativtexts ist hier nicht zu bewerten. Weiterhin zu bewerten: (a) sichtbarer "
                          "Text außerhalb solcher Abbildungen; (b) Text in Abbildungen OHNE Alternativtext; (c) Abbildungen, "
                          "die überwiegend aus Fließtext, Listen oder Tabellen bestehen (Bild von Text) – ihr Text zählt "
                          "als nicht extrahiert, auch mit Alternativtext; (d) Fehler im extrahierten Text selbst "
                          "(zerstückelte Wörter, falsche Zeichen, Dopplungen). Ordne jeden Fehler einer Stufe der Rubrik "
                          "zu (Critical, Major, Minor); die Punktzahl folgt aus dem schwersten Fehler. Beginne die "
                          "Begründung mit der Stufe des schwersten Fehlers ('Critical:', 'Major:', 'Minor:' oder "
                          "'Keine Fehler:'). Zeilen mit dem Vermerk '[im Bild durchgestrichen; …]' sind im Seitenbild "
                          "durchgestrichen, also nicht geltender Inhalt; der Vermerk sagt, ob das PDF das auszeichnet."))
    return items


@builder("title")
def title(ctx, params) -> list[Item]:
    t = (ctx.facts.xmp_title or ctx.facts.info_title or "").strip()
    if not t:
        return []
    heads = [_et(ctx, i, 80) for i in ctx.facts.doc_order() if ctx.role(ctx.facts.elems[i]) in ("H1", "H2", "Title")][:5]
    return [Item("title", 0, None, f"Titel: {t}\nErste Überschriften: {heads}", [_page_png(ctx, 0)], "Bild: erste Seite.")]


@builder("bookmarks")
def bookmarks(ctx, params) -> list[Item]:
    if not ctx.facts.outlines:
        return []
    ol = "\n".join("  " * o.depth + f"{o.title} -> {'S. ' + str(o.target_page + 1) if o.target_page is not None else o.detail}"
                   for o in ctx.facts.outlines[:80])
    heads = _clip("\n".join(f"{ctx.role(ctx.facts.elems[i])} (S. {(ctx.facts.elem_pages(i) or [0])[0] + 1}): {_et(ctx, i, 80)}"
                      for i in ctx.facts.doc_order() if ctx.role(ctx.facts.elems[i]) in ("H1", "H2", "H3", "H4")), 3000)
    return [Item("outline", None, None, f"Lesezeichen:\n{ol}\n\nGetaggte Überschriften:\n{heads or '(keine)'}", [],
                 "Daten: Lesezeichen und Überschriften.")]


@builder("heading_descriptive")
def heading_descriptive(ctx, params) -> list[Item]:
    order = ctx.facts.doc_order()
    items = []
    for k, i in enumerate(order):
        if ctx.role(ctx.facts.elems[i]) not in ("H1", "H2", "H3", "H4", "H5", "H6", "H"):
            continue
        follow = []
        for j in order[k + 1:]:
            r = ctx.role(ctx.facts.elems[j])
            if r.startswith("H") and r[1:].isdigit():
                break
            if r in ("P", "LBody", "Caption", "TD"):
                follow.append(_et(ctx, j, 200))
            if sum(len(x) for x in follow) > 450:
                break
        raw = ctx.facts.elem_text(i, 200).strip()
        items.append(Item(f"heading#{i}", (ctx.facts.elem_pages(i) or [None])[0], ctx.elem_label(i),
                          f"Überschrift: {_et(ctx, i, 150)}\nFolgender Inhalt: {_clip(' '.join(follow), 500)}", [],
                          "Daten: Überschrift und Anfang des zugehörigen Abschnitts.",
                          prefilter=(0, "deterministisch: Überschrift besteht nur aus einer Nummer = Rubrikstufe 0, "
                                        "ohne Modellaufruf") if raw and NUMBER_ONLY.match(raw) else None))
    return items


def _locate(t: str, link_text: str, line: str) -> int:
    """Position of the link text in the paragraph: of several occurrences ("22" in "N = 22 ... predicted).22") the one
    whose preceding letters match the text before the link on its line."""
    key = link_text.strip()[:30]
    if not key:
        return -1
    hits = [m.start() for m in re.finditer(re.escape(key), t)]
    if len(hits) <= 1:
        return hits[0] if hits else -1
    norm = lambda x: re.sub(r"\W", "", x)  # noqa: E731
    j = line.find(key)
    before = norm(line[:j] if j >= 0 else line)[-40:]

    def score(k: int) -> int:
        a = norm(t[:k])[-40:]
        n = 0
        while n < min(len(a), len(before)) and a[-1 - n] == before[-1 - n]:
            n += 1
        return n
    return max(hits, key=score)


def _link_context(ctx, own, link_text: str, width: int = 250, line: str = "") -> str:
    """ADR-0022: text of the nearest block element above the Link (P, LBody, TD, Note, ...), clipped to +-``width``
    characters around the link text - the programmatically determined link context of WCAG 2.2 SC 2.4.4."""
    if own is None:
        return "(keiner)"
    i = ctx.facts.elems[own].parent
    while i is not None and ctx.role(ctx.facts.elems[i]) in ("Link", "Span", "Reference", "Em", "Strong", "Quote"):
        i = ctx.facts.elems[i].parent
    if i is None or ctx.role(ctx.facts.elems[i]) in ("Document", "Part", "Sect", "Div", "Art"):
        return "(keiner)"
    t = re.sub(r"\s+", " ", ctx.facts.elem_text(i, 3000)).strip()
    k = _locate(t, link_text, line)
    if len(t) <= 2 * width:
        return t
    if k < 0:
        return t[:2 * width] + " […]"
    a, b = max(0, k - width), min(len(t), k + len(link_text) + width)
    return ("[…] " if a else "") + t[a:b] + (" […]" if b < len(t) else "")


@builder("link_purpose")
def link_purpose(ctx, params) -> list[Item]:
    from pdfeval.checks.base import overlap
    items = []
    objr = ctx.facts.objr_owner()
    for p in ctx.facts.pages:
        for a in p.annots:
            if a.subtype != "Link":
                continue
            own = objr.get(a.objgen, [None])[0] if a.objgen else None
            lt = _et(ctx, own, 120) if own is not None else ""
            sent = " ".join(l.text for l in p.lines if overlap(l.bbox, a.rect) > 0)[:300]
            items.append(Item(f"link p{p.index + 1}#{a.index}", p.index, ctx.elem_label(own) if own is not None else None,
                              f"Linktext: {lt or '(kein getaggter Text)'}\n/Contents: {a.contents or '(keins)'}\nZeile: {sent}\n"
                              f"Umgebender Absatz (programmatischer Kontext): {_link_context(ctx, own, lt, line=sent)}\nZiel: {a.target}",
                              [], "Daten: Linktext, Beschreibung, umgebende Zeile, umgebender Absatz, Ziel."))
    return items


@builder("focus_order")
def focus_order(ctx, params) -> list[Item]:
    objr = ctx.facts.objr_owner()
    pos = {i: k for k, i in enumerate(ctx.facts.doc_order())}
    items = []
    for p in ctx.facts.pages:
        ann = [a for a in p.annots if a.subtype in ("Link", "Widget")]
        if len(ann) < 2:
            continue
        ann.sort(key=lambda a: pos.get(objr.get(a.objgen, [10**9])[0], 10**9) if a.objgen else 10**9)
        cols = _column_bounds(p)

        def col(a) -> str:
            if len(cols) < 2:
                return ""
            cx = (a.rect[0] + a.rect[2]) / 2
            k = next((i for i, (c0, c1) in enumerate(cols) if c0 <= cx < c1), len(cols) - 1)
            return f", Spalte {k + 1} von {len(cols)}"
        lst = "\n".join(f"{k + 1}. {a.subtype} {a.field_name or ''} {('Linktext: ' + _et(ctx, objr[a.objgen][0], 60)) if a.objgen in objr else ''} "
                        f"@({a.rect[0]:.0f},{p.height - a.rect[3]:.0f}{col(a)})" for k, a in enumerate(ann[:40]))
        layout = f"{len(cols)} Textspalten" if len(cols) > 1 else "einspaltig"
        items.append(Item(f"page {p.index + 1}", p.index, None, f"Satzspiegel: {layout}\n" + lst, [_page_png(ctx, p.index)],
                          f"Bild: Seite. Daten: interaktive Elemente in Strukturreihenfolge (/Tabs={p.tabs}), Position (x, y "
                          "von oben) und Textspalte. Die logische Reihenfolge ist die Lesereihenfolge: bei mehreren Spalten "
                          "zuerst die ganze linke Spalte von oben nach unten, dann die nächste; y-Werte verschiedener Spalten "
                          "sind nicht miteinander zu vergleichen. Links in Fußnoten folgen dem Text ihrer Spalte."))
    return items


@builder("language")
def language(ctx, params) -> list[Item]:
    from pdfeval import langid
    items = []
    for e in ctx.facts.elems:
        if ctx.role(e) not in ("P", "LBody", "Caption", "Quote", "BlockQuote", "TD"):
            continue
        t = _et(ctx, e.idx, 600)
        if len(t.split()) < 15:
            continue
        eff = None
        i = e.idx
        while i is not None:
            if ctx.facts.elems[i].lang:
                eff = ctx.facts.elems[i].lang
                break
            i = ctx.facts.elems[i].parent
        eff = eff or ctx.facts.lang
        items.append(Item(f"elem#{e.idx}", e.page, ctx.elem_label(e.idx), f"Wirksame Sprachangabe: {eff}\nText: {t}", [],
                          "Daten: Passage und die für sie wirksame Sprachangabe."))
        _ = langid
    return items


NUMERIC = re.compile(r"\d+([.,]\d+)?\s?(%|€|\$|kg|km|mm|cm|m|g|h|min|s|°C|°F|GB|MB|EUR|USD)|\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b|\b\d{4,}\b")


@builder("numeric")
def numeric(ctx, params) -> list[Item]:
    return [Item(f"p{pi + 1}:{k}", pi, None, f"Satz: {s}", [], "Daten: Satz mit Zahlen/Daten/Einheiten.")
            for k, (pi, s) in enumerate(_sentences(ctx)) if NUMERIC.search(s)]


@builder("diacritics")
def diacritics(ctx, params) -> list[Item]:
    items = []
    for p in ctx.facts.pages:
        txt = "\n".join(l.text for l in p.lines)
        if re.search(r"[À-ž]|[¨´ˆ]", txt) or (ctx.facts.lang or "")[:2] in ("de", "fr", "tr", "es", "pt", "it", "nl"):
            if len(txt) >= 100:
                items.append(Item(f"page {p.index + 1}", p.index, None, _clip(txt, 4000), [_page_png(ctx, p.index)],
                                  "Bild: Seite. Daten: extrahierter Text."))
    return items


@builder("abbreviations")
def abbreviations(ctx, params) -> list[Item]:
    text = "\n".join(l.text for p in ctx.facts.pages for l in p.lines if l.artifact_ratio <= 0.5)
    seen = {}
    for m in ABBR.finditer(text):
        a = m.group(0).rstrip("s")
        if ROMAN.match(a) or a in seen:
            continue
        s = max(0, m.start() - 150)
        seen[a] = text[s:m.end() + 150].replace("\n", " ")
    return [Item(f"abbr {a}", None, None, f"Abkürzung: {a}\nKontext: {c}", [], "Daten: Abkürzung mit Kontext.") for a, c in seen.items()]


@builder("clear_language")
def clear_language(ctx, params) -> list[Item]:
    ps = sorted(ctx.elems_with_role("P"), key=lambda e: -len(ctx.facts.elem_text(e.idx, 2000)))[:12]
    items = []
    for e in sorted(ps, key=lambda e: e.idx):
        t = _et(ctx, e.idx, 1500)
        sents = [s for s in re.split(r"(?<=[.!?])\s+", t) if s.strip()]
        words = t.split()
        if len(words) < 30:
            continue
        msl = len(words) / max(len(sents), 1)
        mwl = sum(len(w) for w in words) / len(words)
        items.append(Item(f"elem#{e.idx}", e.page, ctx.elem_label(e.idx), f"Text: {t}",
                          [], f"Daten: Absatz. Deterministische Kennzahlen: mittlere Satzlänge {msl:.1f} Wörter, mittlere Wortlänge {mwl:.1f} Zeichen."))
    return items


@builder("summary")
def summary(ctx, params) -> list[Item]:
    words = sum(len(l.text.split()) for p in ctx.facts.pages for l in p.lines)
    if ctx.facts.n_pages < ctx.thresholds["summary_min_pages"] and words < 5000:
        return []
    start = _clip("\n".join(l.text for p in ctx.facts.pages[:2] for l in p.lines), 2500)
    heads = [_et(ctx, i, 80) for i in ctx.facts.doc_order() if ctx.role(ctx.facts.elems[i]) in ("H1", "H2")][:20]
    return [Item("document", 0, None, f"Dokumentanfang:\n{start}\n\nÜberschriften: {heads}", [],
                 f"Daten: Anfang eines Dokuments mit {ctx.facts.n_pages} Seiten / {words} Wörtern.")]


@builder("media_description")
def media_description(ctx, params) -> list[Item]:
    return [Item(f"media p{a.page + 1}#{a.index}", a.page, None, f"{a.subtype}: Beschreibung: {a.contents}", [],
                 "Daten: Beschreibung des Medienobjekts.") for a in ctx.facts.media_annots if (a.contents or "").strip()]


ASPECTS = {
    "timing": lambda s: bool(re.search(r"setTimeOut|setInterval", s.code or "")),
    "pointer": lambda s: s.trigger.split(":")[-1] in ("D", "E", "X"),
    "predictability": lambda s: s.trigger.split(":")[-1].split(">")[0] in ("OpenAction", "O", "Fo", "PO", "PV", "K"),
    "error_messages": lambda s: s.trigger.split(":")[-1] in ("V", "K", "F") or "app.alert" in (s.code or ""),
    "authentication": lambda s: bool(re.search(r"passw|kennwort|\bpin\b|captcha", (s.location + (s.code or "")), re.I)),
    "status_messages": lambda s: bool(re.search(r"\.display\s*=|\.hidden\s*=|\.value\s*=|app\.alert", s.code or "")),
    "hover_and_audio": lambda s: s.trigger.split(":")[-1] in ("E", "X") or bool(re.search(r"media|sound|play\(", s.code or "", re.I)),
}


@builder("script_review")
def script_review(ctx, params) -> list[Item]:
    pred = ASPECTS[params.get("aspect", "timing")]
    return [Item(f"script {k}", None, None, f"Ort: {s.location}\nAuslöser: {s.trigger}\nQuelltext:\n{_clip(s.code or '', 2000)}", [],
                 f"Daten: JavaScript (Aspekt: {params.get('aspect')}).")
            for k, s in enumerate(ctx.facts.scripts) if s.action == "JavaScript" and pred(s)]
