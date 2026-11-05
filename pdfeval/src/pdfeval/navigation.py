"""Navigationsprofil (informativ, nicht Teil von T/S/Q).

Misst Navigationshilfen, die über die 43 Anforderungen hinaus auch sehenden Lesenden helfen:
- **Querverweise** im Fließtext („Kapitel 3.2“, „Kap.9“, „Abbildung 4“, „Tabelle 2“, „Section 2“):
  erkannt, auflösbar (eindeutiges Ziel im Dokument), verlinkt, Link zeigt auf die Zielseite;
- **URLs und E-Mail-Adressen** im Text: erkannt, verlinkt;
- **Inhaltsverzeichnis-Einträge** (Punktführer + Seitenzahl): erkannt, verlinkt;
- **Lesezeichen:** vorhanden, Anzahl.

Eigenständige Implementierung (keine Code-Teilung mit einem Remediation-System, ADR-0001). Präzision
geht vor: Verweise mit Kontext „des/der/of“ („Kap. 7 des Antrags“) oder Aufzählungen mit fehlender
Nummer gelten als *nicht auflösbar* (vermutlich anderes Dokument) und werden nicht als Lücke gezählt.
"""

from __future__ import annotations

import re
import statistics
import unicodedata
from dataclasses import dataclass
from typing import Any, Optional

from pdfeval.facts import DocumentFacts, Glyph

KIND = {**{w: "heading" for w in ("kapitel", "kap.", "abschnitt", "abschn.", "unterkapitel", "section", "sect.", "sec.",
                                   "chapter", "chap.", "ch.")},
        **{w: "figure" for w in ("abbildung", "abb.", "figure", "fig.", "grafik")},
        **{w: "table" for w in ("tabelle", "tab.", "table", "tbl.")}}
NUM = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)\.?[,;:)\]»“\"'!?]*$")
GLUED = re.compile(r"^(kap\.|kapitel|abb\.|abbildung|tab\.|tabelle|abschn\.|abschnitt|fig\.|sec\.|sect\.|ch\.|chap\.)"
                   r"(\d{1,3}(?:\.\d{1,3})*)\.?[,;:)\]»“\"'!?]*$", re.I)
HEAD_NUM = re.compile(r"^\s*(\d{1,3}(?:\.\d{1,3})*)\.?\s+\S")
CAPTION = {"figure": re.compile(r"^\s*(?:abbildung|abb\.|figure|fig\.|grafik)\s*(\d{1,3}(?:\.\d{1,3})*)\s*[:.\-–—]", re.I),
           "table": re.compile(r"^\s*(?:tabelle|tab\.|table)\s*(\d{1,3}(?:\.\d{1,3})*)\s*[:.\-–—]", re.I)}
URL = re.compile(r"^(?:https?://|www\.)[^\s<>\"]+\.[^\s<>\"]+$", re.I)
MAIL = re.compile(r"^[\w.+-]+@[\w-]+(?:\.[\w-]+)+$")
TOC = re.compile(r"^\s*(?:(\d{1,3}(?:\.\d{1,3})*)\.?\s+)?(.+?)\s*(?:\.{3,}|…+)\s*([0-9ivxlcdm]{1,6})\s*$", re.I)
EXTERNAL = {"des", "der", "of"}
ENUM = {"und", "and", "bzw.", "oder", "or", "sowie", ",", "&"}
LEAD, TRAIL = "([{„\"'«‚<", ".,;:)]}»“\"'!?>"


@dataclass
class Word:
    page: int
    text: str
    bbox: tuple[float, float, float, float]
    size: float


def _words(glyphs: list[Glyph], page: int) -> list[Word]:
    out: list[Word] = []
    cur: list[Glyph] = []

    def flush():
        if cur:
            out.append(Word(page, "".join(g.text for g in cur),
                            (min(g.bbox[0] for g in cur), min(g.bbox[1] for g in cur),
                             max(g.bbox[2] for g in cur), max(g.bbox[3] for g in cur)),
                            statistics.median(g.size for g in cur)))
            cur.clear()

    prev = None
    for g in sorted((g for g in glyphs if g.render_mode not in (3, 7) and not g.artifact), key=lambda g: g.seq):
        if not g.text or g.text.isspace():
            flush()
            prev = None
            continue
        if prev is not None:
            same = abs(g.bbox[1] - prev.bbox[1]) < 0.5 * max(prev.size, 1)
            gap = g.bbox[0] - prev.bbox[2]
            if not same or gap > 0.15 * max(prev.size, 1) or gap < -2 * max(prev.size, 1):
                flush()
        cur.append(g)
        prev = g
    flush()
    return out


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKC", t or "").lower()
    t = re.sub(r"^\s*\d{1,3}(?:\.\d{1,3})*\.?\s+", "", t)
    return re.sub(r"[^\w]+", " ", t).strip()


def _covered(bb, links) -> Optional[Any]:
    cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
    for a in links:
        r = a.rect
        if r[0] - 1 <= cx <= r[2] + 1 and r[1] - 1 <= cy <= r[3] + 1:
            return a
    return None


def _visible_url(words: list[Word], i: int) -> tuple[list[str], int, int]:
    """Sichtbare URL inkl. Zeilenumbruch. Liefert mögliche Lesarten: Bei „…-“ am Zeilenende sind beide Varianten
    zulässig (Bindestrich gehört zur URL oder ist Silbentrennung); nach „.“ und „/“ wird angefügt."""
    raw = [words[i].text.strip().lstrip(LEAD)]
    j = i + 1
    while j < len(words):
        prev, nxt = words[j - 1], words[j].text.strip()
        if abs(words[j].bbox[1] - prev.bbox[1]) < 0.5 * max(prev.size, 1):
            break
        core = nxt if nxt.endswith("/") else nxt.rstrip(TRAIL)
        r0 = raw[0]
        if not re.match(r"^[a-z0-9][a-z0-9\-._~%?#=&+:/]*$", core):
            break
        if r0.endswith("-"):
            raw = [x + nxt for x in raw] + [x[:-1] + nxt for x in raw if x.endswith("-")]
        elif r0.endswith(".") and re.match(r"^[a-z]{2,6}(?:/|$)", core):
            raw = [x + nxt for x in raw]
        elif r0.endswith("/") and re.search(r"[a-z]", core) and \
                core.strip("/") not in {"und", "oder", "the", "and", "or", "sowie", "bzw"}:
            raw = [x + nxt for x in raw]
        else:
            break
        j += 1
    return [x if x.endswith("/") else x.rstrip(TRAIL) for x in raw], j - i, j


def _same_url(target: str, visible: str) -> bool:
    def nz(u: str) -> str:
        from urllib.parse import unquote
        u = unquote(u or "").strip().lower()
        if u.startswith("mailto:"):
            u = u.split("?", 1)[0].strip()  # Betreff/CC sind kein Teil der Adresse
        u = re.sub(r"^https?://", "", u)
        u = re.sub(r"^www\.", "", u)
        return u.rstrip("/")
    return nz(target) == nz(visible if not visible.lower().startswith("www.") else "https://" + visible)


def _unique(pairs):
    seen: dict[str, list] = {}
    for k, v in pairs:
        seen.setdefault(k, []).append(v)
    return {k: v[0] for k, v in seen.items() if len(v) == 1}


def navigation_profile(facts: DocumentFacts, role_of) -> dict[str, Any]:
    """role_of(elem) -> effective standard role (CheckContext.role)."""
    pages = facts.pages
    body = statistics.median([l.size for p in pages for l in p.lines if len(l.text) > 40] or [10.0])
    # --- targets ------------------------------------------------------------------------------------
    head_pairs: list[tuple[str, int]] = []
    title_pairs: list[tuple[str, int]] = []
    for i in facts.doc_order():
        e = facts.elems[i]
        if role_of(e) in ("H1", "H2", "H3", "H4", "H5", "H6"):
            t, pg = facts.elem_text(i, 200), (facts.elem_pages(i) or [None])[0]
            if pg is None:
                continue
            if m := HEAD_NUM.match(t):
                head_pairs.append((m.group(1), pg))
            if _norm(t):
                title_pairs.append((_norm(t), pg))
    if not head_pairs:  # ungetaggt: visuelle Überschriften (größer oder fett, kurz, nummeriert)
        for p in pages:
            for l in p.lines:
                if len(l.text) < 120 and (l.size >= 1.15 * body or l.bold) and (m := HEAD_NUM.match(l.text)):
                    head_pairs.append((m.group(1), p.index))
                    title_pairs.append((_norm(l.text), p.index))
    caps: dict[str, list[tuple[str, int]]] = {"figure": [], "table": []}
    caption_lines: set[tuple[int, float]] = set()
    for p in pages:
        for l in p.lines:
            for kind, rx in CAPTION.items():
                if m := rx.match(l.text):
                    caps[kind].append((m.group(1), p.index))
                    caption_lines.add((p.index, round(l.bbox[1], 1)))
    targets = {"heading": _unique(head_pairs), "figure": _unique(caps["figure"]), "table": _unique(caps["table"])}
    by_title = _unique(title_pairs)

    xr = {"detected": 0, "resolvable": 0, "not_resolvable": 0, "linked": 0, "correct_target": 0}
    ur = {"detected": 0, "linked": 0, "correct_target": 0}
    toc = {"detected": 0, "resolvable": 0, "linked": 0, "correct_target": 0}
    missing: list[str] = []
    wrong: list[str] = []
    for p in pages:
        links = [a for a in p.annots if a.subtype == "Link"]
        words = _words(p.glyphs, p.index)
        # TOC lines (whole line)
        for l in p.lines:
            if not (m := TOC.match(l.text)):
                continue
            toc["detected"] += 1
            num, title = m.group(1), m.group(2)
            pg = (targets["heading"].get(num) if num else None)
            pg = pg if pg is not None else by_title.get(_norm(title))
            if pg is None:
                continue
            toc["resolvable"] += 1
            a = next((a for a in links if a.rect[0] <= (l.bbox[0] + l.bbox[2]) / 2 <= a.rect[2]
                      and a.rect[1] - 1 <= (l.bbox[1] + l.bbox[3]) / 2 <= a.rect[3] + 1), None)
            if a is not None:
                toc["linked"] += 1
                toc["correct_target"] += int(a.target == f"page {pg + 1}")
        # cross-references and URLs
        i = 0
        while i < len(words):
            w = words[i]
            core = w.text.strip().lstrip(LEAD)
            g = GLUED.match(core)
            kind, num, span, j = None, None, [w], i + 1
            rng = re.match(r"^(kap\.|kapitel|abb\.|abbildung|tab\.|tabelle|abschn\.|abschnitt)\s*\d{1,3}(?:\.\d{1,3})*\s*[-–—]\s*\d",
                           core, re.I)
            if rng:  # „Kap.6-7“: Bereich ohne Einzelziel -> erkannt, nicht auflösbar
                xr["detected"] += 1
                xr["not_resolvable"] += 1
                i += 1
                continue
            if g:
                kind, num = KIND.get(g.group(1).lower()), g.group(2)
            elif KIND.get(core.lower().rstrip(",;:")) and i + 1 < len(words) and (m := NUM.match(words[i + 1].text.strip())):
                kind, num, span, j = KIND[core.lower().rstrip(",;:")], m.group(1), [w, words[i + 1]], i + 2
            if kind is not None:
                # gesperrte Zahl „Kap.1 0“ = 10
                while j < len(words) and re.match(r"^\d{1,2}\.?[,;:)]*$", words[j].text) and \
                        abs(words[j].bbox[1] - span[-1].bbox[1]) < 0.5 * span[-1].size and \
                        -0.5 <= words[j].bbox[0] - span[-1].bbox[2] < 0.15 * span[-1].size and \
                        not re.search(r"[.,;:)]$", span[-1].text):
                    num += re.match(r"^\d+", words[j].text).group(0)
                    span.append(words[j])
                    j += 1
                is_caption = (p.index, round(w.bbox[1], 1)) in caption_lines and i == 0
                if (p.index, round(w.bbox[1], 1)) in caption_lines and re.search(r"[:.\-–—]$", span[-1].text):
                    i = j  # „Abbildung 1:“ am Anfang der Bildunterschrift ist das Ziel selbst
                    continue
                xr["detected"] += 1
                nxt = words[j].text.strip().lower() if j < len(words) else ""
                enum = []
                k = j
                while k + 1 < len(words) and words[k].text.strip().lower() in ENUM and (m2 := NUM.match(words[k + 1].text.strip())):
                    enum.append(m2.group(1))
                    k += 2
                pg = targets[kind].get(num)
                is_range = nxt in ("-", "–", "—", "bis", "to") or bool(re.match(r"^[-–—]\d", nxt)) or \
                    bool(re.search(r"[-–—]$", span[-1].text))
                if nxt in EXTERNAL or is_range or pg is None or any(n not in targets[kind] for n in enum):
                    xr["not_resolvable"] += 1
                else:
                    head_here = kind == "heading" and pg == p.index and any(
                        HEAD_NUM.match(l.text) and HEAD_NUM.match(l.text).group(1) == num and
                        l.bbox[1] - 1 <= w.bbox[1] <= l.bbox[3] + 1 for l in p.lines)
                    if head_here or is_caption:
                        i = j
                        continue
                    xr["resolvable"] += 1
                    a = next((x for x in (_covered(sw.bbox, links) for sw in span) if x is not None), None)
                    if a is not None:
                        xr["linked"] += 1
                        if a.target == f"page {pg + 1}":
                            xr["correct_target"] += 1
                        elif len(wrong) < 10:
                            wrong.append(f"S. {p.index + 1}: „{' '.join(s.text for s in span)}“ → {a.target} (erwartet: page {pg + 1})")
                    elif len(missing) < 15:
                        missing.append(f"S. {p.index + 1}: „{' '.join(s.text for s in span)}“ → S. {pg + 1}")
                i = j
                continue
            t = core.rstrip(TRAIL)
            if URL.match(t) or MAIL.match(t):
                ur["detected"] += 1
                fulls, parts, j = _visible_url(words, i)
                full = fulls[0]
                a = _covered(w.bbox, links)
                if a is not None and (a.target or "").lower().startswith(("http", "mailto", "www")):
                    ur["linked"] += 1
                    if any(_same_url(a.target, f if not MAIL.match(f) else "mailto:" + f) for f in fulls):
                        ur["correct_target"] += 1
                    elif len(wrong) < 10:
                        wrong.append(f"S. {p.index + 1}: sichtbar „{full[:70]}“ → Link {a.target[:70]}")
                elif len(missing) < 15:
                    missing.append(f"S. {p.index + 1}: {full[:60]} (nicht klickbar)")
                i = j
                continue
            i += 1

    def share(a, b):
        return round(a / b, 4) if b else None

    parts = [(xr["linked"], xr["resolvable"]), (ur["linked"], ur["detected"]), (toc["linked"], toc["resolvable"])]
    tot_l, tot_n = sum(a for a, _ in parts), sum(b for _, b in parts)
    return {
        "informative": True,
        "note": "Nicht Teil von T/S/Q und keine Anforderung aus Tabelle 3; misst Navigationshilfen für alle Lesenden.",
        "cross_references": {**xr, "linked_share": share(xr["linked"], xr["resolvable"]),
                             "correct_share": share(xr["correct_target"], xr["linked"])},
        "urls": {**ur, "linked_share": share(ur["linked"], ur["detected"]),
                 "correct_share": share(ur["correct_target"], ur["linked"])},
        "toc": {**toc, "linked_share": share(toc["linked"], toc["resolvable"])},
        "bookmarks": {"present": bool(facts.outlines), "count": len(facts.outlines)},
        "linked_share": share(tot_l, tot_n),
        "unlinked_examples": missing,
        "wrong_target_examples": wrong,
    }
