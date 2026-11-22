"""Stage 4b - Navigation enhancement (deterministic, no AI).

Adds *invisible* navigation links that the source document lacks, without touching
page content (the writer creates Link annotations with ``/Border [0 0 0]`` and no
appearance stream, so the rendered pages stay pixel-identical):

* **internal cross-references** - "Kapitel 3.2", "Abschnitt 2", "Abbildung 4",
  "Abb. 4", "Tabelle 2", "Figure 3", "Table 1", "Section 2.1" ... -> the numbered
  heading / the figure or table whose caption carries that number;
* **table-of-contents entries** - TOC lines (TOCI, or lines with dot leaders and a
  trailing page number) -> the heading with the same number or title;
* **URLs and e-mail addresses** written as plain text -> URI / mailto links.

TOC entries that the source already links are not linked again. The existing link is marked with the heading it
belongs to (``nav_kind = "toc_existing"``); the writer checks its destination and corrects it when it misses the
heading (other page, whole page, or not just above the heading; see ``pikepdf_writer._retarget_toc_links``).

Precision before recall: a link is only created when the target is *unique*
(exactly one heading with that number, exactly one caption "Abbildung 4"), the
reference does not point into itself, the text is not already covered by an
existing link, and the page is unrotated.  Every skipped candidate is counted and
unresolved references are reported, so the decision is auditable.

In *rebuild* mode the reference words are moved into a new ``Link`` element
(``Reference > Link`` inside ``TOCI``, as ISO 32005 requires).  In *preserve*
mode the existing tree is kept; the writer nests a ``Link`` (OBJR) into the
existing element that owns the text.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

from pdfa11y.ir.models import (
    Annotation, BBox, ContentRef, DocumentIR, Element, Evidence, PageIR, Provenance, Role, Severity, TextSpan,
)
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

KIND_WORDS = {
    "heading": ["kapitel", "kap.", "abschnitt", "abschn.", "unterkapitel", "unterabschnitt", "section", "sect.",
                "sec.", "chapter", "chap.", "ch."],
    "figure": ["abbildung", "abb.", "figure", "fig.", "grafik", "figs.", "figures", "abbildungen"],
    "table": ["tabelle", "tab.", "table", "tbl.", "tables", "tabellen"],
}
WORD_TO_KIND = {w: k for k, ws in KIND_WORDS.items() for w in ws}
NUM_RE = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)\.?([,;:)\]»“\"'!?]*)$")
HEAD_NUM_RE = re.compile(r"^\s*(\d{1,3}(?:\.\d{1,3})*)\.?\s+\S")
CAPTION_RE = {
    "figure": re.compile(r"^\s*(?:abbildung|abb\.|figure|fig\.|grafik)\s*(\d{1,3}(?:\.\d{1,3})*)\s*[:.\-–—]", re.I),
    "table": re.compile(r"^\s*(?:tabelle|tab\.|table)\s*(\d{1,3}(?:\.\d{1,3})*)\s*[:.\-–—]", re.I),
}
# D67: an element the structure stage already tagged as Caption names its figure/table by the number alone
# ("FIGURE 4.10 James Gillray, ..."); for paragraphs the punctuation after the number stays required
CAPTION_ROLE_RE = {
    "figure": re.compile(r"^\s*(?:abbildung|abb\.|figure|fig\.|grafik)\s*(\d{1,3}(?:\.\d{1,3})*)(?=[\s:.\-–—]|$)", re.I),
    "table": re.compile(r"^\s*(?:tabelle|tab\.|table)\s*(\d{1,3}(?:\.\d{1,3})*)(?=[\s:.\-–—]|$)", re.I),
}
URL_RE = re.compile(r"^(?:https?://|www\.)[^\s<>\"]+\.[^\s<>\"]+$", re.I)
EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+(?:\.[\w-]+)+$")
# dot leaders "...." or spaced ". . . ." (LaTeX \dotfill / tocloft)
TOC_LEADER = r"(?:\.\s?){3,}"
TOC_LINE_RE = re.compile(r"^\s*(?:(\d{1,3}(?:\.\d{1,3})*)\.?\s+)?(.+?)\s*(?:" + TOC_LEADER + r"|…+|\s{2,}|\t)\s*([0-9ivxlcdm]{1,6})\s*$", re.I)
# TOCI entries with the page number first ("11 Die Universität Münster kurz vorgestellt"); the number is a page
# number, not a section number, so the heading is matched by title only
TOC_LEAD_ENTRY_RE = re.compile(r"^\s*[0-9ivxlcdm]{1,4}\s+(.+?)\s*$", re.I)
SOURCE_ROLES = {Role.P, Role.LBODY, Role.LI, Role.TD, Role.TH, Role.TOCI, Role.SPAN, Role.NOTE, Role.QUOTE,
                Role.CAPTION}
LEAD_PUNCT = "([{„\"'«‚<"
TRAIL_PUNCT = ".,;:)]}»“\"'!?>"


class NavigationParams(AdapterParams):
    cross_references: bool = True
    toc: bool = True
    urls: bool = True
    max_existing_overlap: float = 0.3  # skip when an existing link covers this share of the candidate
    url_slug_hyphen: bool = True  # join URLs broken at a hyphen inside slug paths (_slug_hyphen)
    url_same_line: bool = True  # join a URL split into touching runs on one line (2026-11-20)
    # D67: an existing link whose internal destination is not in this document (excerpt of a book) is led to the
    # figure/table/section it names if that exists here, otherwise removed (its text stays, without a Link tag)
    dead_links: bool = True


def auto_write_mode(ir: DocumentIR) -> str:
    """Mirror of the writer's ``mode: auto`` rule (preserve a usable existing tree, else rebuild)."""
    from_existing = [e for e in ir.elements.values() if e.existing_objgen is not None]
    return "preserve" if (ir.tagging.usable and from_existing and
                          len(from_existing) >= 0.9 * max(1, len(ir.elements) - 1)) else "rebuild"


def to_user_space(b: BBox, p: PageIR) -> Optional[BBox]:
    """Inverse of the parser's user->page-space transform (unrotated pages only)."""
    if p.rotation % 360 != 0 or p.layout_rotation % 360 != 0:
        return None
    x0m, y0m = p.mediabox[0], p.mediabox[1]
    return BBox(x0=b.x0 + x0m, y0=b.y0 + y0m, x1=b.x1 + x0m, y1=b.y1 + y0m)


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKC", t).lower()
    t = re.sub(r"^\s*\d{1,3}(?:\.\d{1,3})*\.?\s+", "", t)
    return re.sub(r"[^\w]+", " ", t).strip()


GLUED_RE = re.compile(r"^(kap\.|kapitel|abb\.|abbildung|tab\.|tabelle|abschn\.|abschnitt|fig\.|sec\.|sect\.|ch\.|chap\.)"
                      r"(\d{1,3}(?:\.\d{1,3})*)\.?([,;:)\]»“\"'!?]*)$", re.I)
FRAG_RE = re.compile(r"^\d{1,2}\.?[,;:)\]]*$")
EXTERNAL_NEXT = {"des", "der", "of"}  # "Kapitel 7 des Antrags", "Section 3 of the Act" -> another document
ENUM_WORDS = {"und", "and", "bzw.", "oder", "or", "sowie", ",", "&"}


def _same_line_tight(a: TextSpan, b: TextSpan) -> bool:
    """b continues a without a word gap (letter-spaced numbers such as 'Kap.1 0' = 10)."""
    size = max(a.font_size, 1.0)
    return a.page == b.page and abs(a.bbox.cy - b.bbox.cy) < 0.5 * size and -0.5 <= b.bbox.x0 - a.bbox.x1 < 0.15 * size


def _parse_reference(toks: list[TextSpan], i: int):
    """Return (kind, number, tokens, next_index, word) for a reference starting at toks[i], else None."""
    core = toks[i].text.strip().lstrip(LEAD_PUNCT)
    g = GLUED_RE.match(core)
    if g:
        word, num, trail = g.group(1), g.group(2), g.group(3)
        kind = WORD_TO_KIND.get(word.lower())
        used, j = [toks[i]], i + 1
    else:
        kind = WORD_TO_KIND.get(core.lower().rstrip(",;:"))
        if not kind or i + 1 >= len(toks):
            return None
        m = NUM_RE.match(toks[i + 1].text.strip())
        if not m:
            return None
        word, num, trail = core, m.group(1), m.group(2)
        used, j = [toks[i], toks[i + 1]], i + 2
    if kind is None:
        return None
    # letter-spaced continuation of the number: "Kap.1" "0." -> 10 (only without trailing punctuation so far)
    while not trail and j < len(toks) and FRAG_RE.match(toks[j].text.strip()) and _same_line_tight(used[-1], toks[j]):
        frag = toks[j].text.strip()
        digits = re.match(r"^\d+", frag).group(0)
        num = num + digits
        trail = frag[len(digits):]  # a trailing "." or "," ends the number
        used.append(toks[j])
        j += 1
    return kind, num, used, j, word


def _external_context(toks: list[TextSpan], j: int) -> bool:
    return j < len(toks) and toks[j].text.strip().lower() in EXTERNAL_NEXT


def _range_context(toks: list[TextSpan], j: int) -> bool:
    """'Kap. 6 - 7', 'Kap. 6–7', 'Kapitel 6 bis 8': a range has no single target -> not linked."""
    if j < len(toks):
        t = toks[j].text.strip().lower()
        if t in ("-", "–", "—", "bis", "to") or re.match(r"^[-–—]\d", t):
            return True
    return bool(j > 0 and re.search(r"[-–—]$", toks[j - 1].text.strip()))


def _enumerated_numbers(toks: list[TextSpan], j: int) -> list[str]:
    """Numbers enumerated right after a reference: 'Kap. 7 und 12', 'Abb. 2, 3'."""
    out = []
    while j + 1 < len(toks) and toks[j].text.strip().lower() in ENUM_WORDS:
        m = NUM_RE.match(toks[j + 1].text.strip())
        if not m:
            break
        out.append(m.group(1))
        j += 2
    return out


def _dead_link_target(pre: list[TextSpan], ltoks: list[TextSpan], targets: dict[str, dict[str, Element]]):
    """D67: (kind, number, target) for the text of a dead link, read together with up to four preceding words:
    "fig. 4.3" in the link, or "4.10" after "figs. 4.9 and"."""
    if not ltoks:
        return None
    window = pre + ltoks
    lids = {s.id for s in ltoks}
    lnum = NUM_RE.match(ltoks[-1].text.strip().lstrip(LEAD_PUNCT))
    for i in range(len(window)):
        ref = _parse_reference(window, i)
        if ref is None:
            continue
        kind, num, used, j, _ = ref
        nums = [num] + _enumerated_numbers(window, j)
        if any(u.id in lids for u in used):
            pick = num
        elif lnum and lnum.group(1) in nums and j <= len(window):
            pick = lnum.group(1)
        else:
            continue
        t = targets.get(kind, {}).get(pick)
        if t is not None:
            return kind, pick, t
    return None


URL_CONT_RE = re.compile(r"^[a-z0-9][a-z0-9\-._~%?#=&+:/]*$")  # ASCII URL characters, lowercase start
CONT_TLD_RE = re.compile(r"^[a-z]{2,6}(?:/[a-z0-9\-._~%?#=&+:/]*)?$")  # after "….": "de/event/4505/"
PROSE = {"und", "oder", "sowie", "bzw", "auf", "unter", "über", "in", "im", "an", "am", "zu", "zum", "zur", "mit", "von",
         "the", "and", "or", "for", "to", "of", "at", "on", "via", "bei", "per", "ist", "sind", "wird", "werden"}


SLUG_WORD = re.compile(r"[a-zäöüß]{2,}$")


def _slug_hyphen(raw: str, cont: str) -> bool:
    """A line-end hyphen inside a slug path is part of the URL: the segment before the break already has two
    hyphen-joined words and the continuation consists of hyphen-joined words as well."""
    if "/" not in raw.split("//", 1)[-1]:
        return False  # no path: a hyphen in a host name is not decided here
    seg = raw.rsplit("/", 1)[-1][:-1]  # last path segment without the line-end hyphen
    words = seg.split("-")
    first = cont.strip("/").split("/", 1)[0].split("-")
    return (len(words) >= 3 and all(SLUG_WORD.match(w) for w in words)
            and len(first) >= 2 and all(SLUG_WORD.match(w) for w in first))


def _join_wrapped_url(toks: list[TextSpan], i: int, slug: bool = True,
                      same_line: bool = True) -> tuple[list[TextSpan], str, int, bool]:
    """Join a URL broken at a line end. Returns (tokens, url, next_index, ambiguous).

    * '…' + '.' at the line end + TLD-like start ('de/…')        -> joined (the dot belongs to the URL)
    * '…/' + lowercase ASCII path that is not a prose word         -> joined
    * '…-' + continuation                                          -> ambiguous: real hyphen ('behinderte-und-') or
      typographic hyphenation ('meldeangelegen-heiten') cannot be told apart without fetching -> not linked,
      except for slug paths (``_slug_hyphen``): the broken path segment already joins >= 2 words with hyphens and
      the continuation does too ('referat-fuer-behinderte-und-' + 'chronisch-kranke-studierende') -> joined
    """
    raw = toks[i].text.strip().lstrip(LEAD_PUNCT)
    used, j = [toks[i]], i + 1
    while j < len(toks):
        nxt = toks[j].text.strip()
        prev = used[-1]
        new_line = abs(toks[j].bbox.cy - prev.bbox.cy) >= 0.5 * max(prev.font_size, 1) or toks[j].page != prev.page
        if not new_line:
            # same line: a run that touches the URL without a space or word gap is part of it (the source split the
            # URL into two text operators, e.g. "http://dx.doi.org/10." + "5772/intechopen.90696"; 2026-11-20)
            gap = toks[j].bbox.x0 - prev.bbox.x1
            glued = (gap <= 0.12 * max(prev.font_size, 1) and not prev.space_after and not prev.space_char_after
                     and not toks[j].space_char_before and nxt and not any(ch.isspace() for ch in toks[j].text))
            core = nxt.rstrip(TRAIL_PUNCT)  # a run of punctuation alone ("." "," after the URL) is not part of it
            if same_line and glued and core and URL_CONT_RE.match(core):
                raw += nxt
                used.append(toks[j])
                j += 1
                continue
            break
        core = nxt if nxt.endswith("/") else nxt.rstrip(TRAIL_PUNCT)
        if raw.endswith("-") and URL_CONT_RE.match(core):
            if slug and _slug_hyphen(raw, core):
                joined = raw + nxt
                return used + [toks[j]], (joined if joined.endswith("/") else joined.rstrip(TRAIL_PUNCT)), j + 1, False
            return used + [toks[j]], raw + nxt, j + 1, True
        if raw.endswith(".") and CONT_TLD_RE.match(core):
            raw += nxt
        elif raw.endswith("/") and URL_CONT_RE.match(core) and re.search(r"[a-z]", core) and \
                core.lower().strip("/") not in PROSE:  # "…/4505/" + "11" (a date) is not a continuation
            raw += nxt
        else:
            break
        used.append(toks[j])
        j += 1
    return used, (raw if raw.endswith("/") else raw.rstrip(TRAIL_PUNCT)), j, False


def _lines(spans: list[TextSpan]) -> list[list[TextSpan]]:
    groups: list[list[TextSpan]] = []
    for s in spans:
        if groups and s.page == groups[-1][-1].page and \
                abs(s.bbox.cy - groups[-1][-1].bbox.cy) < 0.5 * max(s.font_size, groups[-1][-1].font_size, 1):
            groups[-1].append(s)
        else:
            groups.append([s])
    return groups


class NavigationLinks(StageAdapter):
    name = "navigation_links"
    stage = Stage.ENRICH
    version = "1.0"
    description = "Invisible links for plain-text cross-references, TOC entries and URLs (target must be unique)."
    Params = NavigationParams

    def prov(self, method: str) -> Provenance:
        return Provenance(stage="enrich", adapter=self.name, adapter_version=self.version, method=method)

    def run(self, ir: Optional[DocumentIR], ctx, params: NavigationParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        mode = auto_write_mode(ir)
        spans = ir.span_index()
        c = {k: 0 for k in ("heading", "figure", "table", "toc", "url", "email", "refs_found", "no_target",
                            "ambiguous_target", "self_reference", "already_linked", "skipped_rotated", "annotations",
                            "external_reference", "range_reference", "url_wrapped", "url_ambiguous_wrap",
                            "toc_existing_checked", "footnote", "footnote_existing_link", "footnote_mark_unlinked",
                            "dead_link_retargeted", "dead_link_removed")}
        lang_de = (ir.metadata.lang or "").lower().startswith("de")

        # ---- targets (unique only) -------------------------------------------------
        def unique(pairs: list[tuple[str, Element]]) -> tuple[dict[str, Element], set[str]]:
            seen: dict[str, list[Element]] = {}
            for k, e in pairs:
                seen.setdefault(k, []).append(e)
            return {k: v[0] for k, v in seen.items() if len(v) == 1}, {k for k, v in seen.items() if len(v) > 1}

        heads = [e for e in ir.elements.values() if e.role.heading_level and e.text.strip() and e.pages]
        head_by_num, head_amb = unique([(m.group(1), e) for e in heads if (m := HEAD_NUM_RE.match(e.text))])
        head_by_title, _ = unique([(_norm(e.text), e) for e in heads if _norm(e.text)])
        cap_maps: dict[str, dict[str, Element]] = {}
        cap_amb: dict[str, set[str]] = {}
        caption_ids: set[str] = set()
        for kind, rx in CAPTION_RE.items():
            pairs = []
            for e in ir.elements.values():
                m = (CAPTION_ROLE_RE[kind] if e.role == Role.CAPTION else rx).match(e.text or "")
                if e.role in (Role.CAPTION, Role.P) and e.text and e.pages and m:
                    target = ir.elements.get(e.caption_for) if e.caption_for else None
                    pairs.append((m.group(1), target if target is not None and target.pages else e))
                    caption_ids.add(e.id)
            cap_maps[kind], cap_amb[kind] = unique(pairs)
        targets = {"heading": head_by_num, **cap_maps}
        ambiguous = {"heading": head_amb, **cap_amb}

        existing: dict[int, list[BBox]] = {p.index: [a.rect for a in p.annotations if a.subtype == "Link"]
                                           for p in ir.pages}
        used: set[str] = set()
        unresolved: list[str] = []
        unresolved_urls: list[str] = []
        counter = 0

        def covered(b: BBox, page: int) -> bool:
            return any(b.intersection_area(r) >= params.max_existing_overlap * max(b.area, 1e-6)
                       for r in existing.get(page, []))

        def target_point(t: Element) -> tuple[int, tuple[float, float]]:
            pg = t.pages[0]
            b = t.bbox
            ub = to_user_space(b, ir.pages[pg]) if b else None
            if ub is None:
                return pg, (ir.pages[pg].mediabox[0], ir.pages[pg].mediabox[3])
            return pg, (round(ub.x0, 2), round(min(ub.y1 + 6, ir.pages[pg].mediabox[3]), 2))

        def mark_existing_toc_link(line: list[TextSpan], t: Element) -> bool:
            """An existing internal link covers this TOC line: remember which heading it must reach."""
            pg = line[0].page
            b = BBox.union_all([s.bbox for s in line])
            best, area = None, 0.0
            for a in ir.pages[pg].annotations:
                if a.generated or a.subtype != "Link" or a.uri or a.objgen is None:
                    continue
                ov = b.intersection_area(a.rect)
                if ov > area:
                    best, area = a, ov
            if best is None or area < params.max_existing_overlap * max(b.area, 1e-6) or best.target_element_id:
                return False
            best.target_page, best.target_xy = target_point(t)
            best.target_element_id, best.nav_kind = t.id, "toc_existing"
            c["toc_existing_checked"] += 1
            return True

        def label(kind: str, num: Optional[str], t: Optional[Element]) -> str:
            names = {"heading": ("Abschnitt", "Section"), "figure": ("Abbildung", "Figure"),
                     "table": ("Tabelle", "Table"), "toc": ("Abschnitt", "Section"), "footnote": ("Fußnote", "Footnote")}
            if t is None:
                return ""
            name = names[kind][0 if lang_de else 1]
            page = t.pages[0] + 1
            title = re.sub(r"\s+", " ", t.text).strip()[:90]
            if kind == "footnote":
                return f"Fußnote {num} (PDF-Seite {page})" if lang_de else f"Footnote {num} (PDF page {page})"
            if kind in ("figure", "table"):
                cap = next((x for x in ir.elements.values() if x.caption_for == t.id), None)
                title = re.sub(r"\s+", " ", (cap.text if cap else t.text)).strip()[:90] or f"{name} {num}"
                return (f"Gehe zu {title} (PDF-Seite {page})" if lang_de else f"Go to {title} (PDF page {page})")
            return (f"Gehe zu {name} {title} (PDF-Seite {page})" if lang_de else
                    f"Go to {name.lower()} {title} (PDF page {page})")

        def make_link(src: Element, toks: list[TextSpan], kind: str, *, target: Optional[Element] = None,
                      uri: Optional[str] = None, num: Optional[str] = None) -> bool:
            nonlocal counter
            groups = _lines(toks)
            boxes = [BBox.union_all([s.bbox for s in g]) for g in groups]
            if any(to_user_space(b, ir.pages[g[0].page]) is None for b, g in zip(boxes, groups)):
                c["skipped_rotated"] += 1
                return False
            if any(covered(b, g[0].page) for b, g in zip(boxes, groups)):
                c["already_linked"] += 1
                return False
            desc = uri if uri else label(kind, num, target)
            tpage, txy = target_point(target) if target is not None else (None, None)
            refs: list[ContentRef] = []
            seq0 = {r.ref_id: r.seq for r in src.content if r.kind == "span"}
            for b, g in zip(boxes, groups):
                pg = g[0].page
                rect = BBox(x0=b.x0 - 0.5, y0=b.y0 - 1, x1=b.x1 + 0.5, y1=b.y1 + 1)
                aid = f"p{pg}-nav{counter}"
                counter += 1
                ir.pages[pg].annotations.append(Annotation(
                    id=aid, page=pg, subtype="Link", rect=rect, rect_user=to_user_space(rect, ir.pages[pg]),
                    annot_index=-1, uri=uri, contents=desc[:500], generated=True, nav_kind=kind,
                    target_element_id=target.id if target is not None else None, target_page=tpage, target_xy=txy))
                existing.setdefault(pg, []).append(rect)
                refs.append(ContentRef(kind="annotation", ref_id=aid, page=pg, seq=min(seq0.get(s.id, 0) for s in g)))
                c["annotations"] += 1
            for s in toks:
                used.add(s.id)
            c[kind] += 1
            if mode == "rebuild":
                ids = {s.id for s in toks}
                moved = [r for r in src.content if r.kind == "span" and r.ref_id in ids]
                src.content = [r for r in src.content if not (r.kind == "span" and r.ref_id in ids)]
                link = Element(id=f"nav{counter}", role=Role.LINK, parent_id=src.id, content=moved + refs,
                               pages=sorted({s.page for s in toks}), bbox=boxes[0],
                               text=" ".join(s.text for s in toks), source_adapter=self.name,
                               provenance=[self.prov(f"rule:nav-{kind}")],
                               evidence=[Evidence(kind=f"nav_{kind}", value=uri or (target.id if target else None),
                                                  detail=desc[:200])])
                holder = src
                if src.role == Role.TOCI:  # ISO 32005: TOCI > Reference > Link
                    holder = Element(id=f"navref{counter}", role=Role.REFERENCE, parent_id=src.id,
                                     pages=link.pages, bbox=link.bbox, text=link.text, source_adapter=self.name,
                                     provenance=[self.prov("rule:toci-reference")])
                    ir.elements[holder.id] = holder
                    src.children.append(holder.id)
                    link.parent_id = holder.id
                ir.elements[link.id] = link
                holder.children.append(link.id)
            return True

        # ---- TOC entries whose existing links the structure stage already placed under the TOCI ---------------
        if params.toc:
            annots = {a.id: a for pg in ir.pages for a in pg.annotations}
            for el in [e for e in ir.elements.values() if e.role == Role.TOCI and e.text]:
                txt = re.sub(r"\s+", " ", el.text).strip()
                m = TOC_LINE_RE.match(txt)
                if m:
                    num, title = m.group(1), m.group(2)
                    t = (head_by_num.get(num) if num else None) or head_by_title.get(_norm(title))
                elif (ml := TOC_LEAD_ENTRY_RE.match(txt)):
                    t = head_by_title.get(_norm(ml.group(1)))
                else:
                    continue
                if t is None or t.id == el.id:
                    continue
                stack, refs = [el.id], []
                while stack:
                    x = ir.elements[stack.pop()]
                    refs += [r.ref_id for r in x.content if r.kind == "annotation"]
                    stack += x.children
                for rid in refs:
                    a = annots.get(rid)
                    if a is None or a.generated or a.subtype != "Link" or a.uri or a.objgen is None or a.target_element_id:
                        continue
                    a.target_page, a.target_xy = target_point(t)
                    a.target_element_id, a.nav_kind = t.id, "toc_existing"
                    c["toc_existing_checked"] += 1
                    used.update(r.ref_id for r in el.content if r.kind == "span")

        # ---- footnote marks -> their Note (D55; the structure stage recorded the mark) -------------------------
        if mode == "rebuild":
            owner_of = {r.ref_id: e for e in ir.elements.values() if e.role in SOURCE_ROLES and e.role != Role.NOTE
                        for r in e.content if r.kind == "span"}
            spans_by_id = ir.span_index()
            for note in [e for e in ir.elements.values() if e.role == Role.NOTE and e.attributes.get("footnote_mark")]:
                mark = spans_by_id.get(note.attributes["footnote_mark"])
                src = owner_of.get(note.attributes["footnote_mark"])
                if mark is not None and src is None:
                    # D63: the source already links the mark (publisher's footnote link, 01030000000001.pdf): keep
                    # that Link and connect it with the Note by /Ref in both directions
                    link = next((e for e in ir.elements.values() if e.role == Role.LINK
                                 and any(r.ref_id == mark.id for r in e.content)), None)
                    if link is not None:
                        link.attributes["ref_ids"] = [note.id]
                        note.attributes.setdefault("ref_ids", []).append(link.id)
                        aids = {r.ref_id for r in link.content if r.kind == "annotation"}
                        for pg in link.pages:
                            for a in ir.pages[pg].annotations:
                                if a.id in aids and a.subtype == "Link" and not a.uri and not a.generated:
                                    # its destination is checked and, if it misses the Note, corrected by the writer
                                    a.target_page, a.target_xy = target_point(note)
                                    a.target_element_id, a.nav_kind = note.id, "footnote_existing"
                                    if not (a.contents or "").strip():
                                        a.contents = label("footnote", note.attributes.get("footnote_number"), note)
                        c["footnote_existing_link"] += 1
                        continue
                if mark is None or src is None or mark.id in used:
                    c["footnote_mark_unlinked"] += 1
                    continue
                if make_link(src, [mark], "footnote", target=note, num=note.attributes.get("footnote_number")):
                    link = next((e for e in ir.elements.values() if e.role == Role.LINK
                                 and any(r.ref_id == mark.id for r in e.content)), None)
                    if link is not None:  # the writer sets /Ref in both directions (PDF/UA-2 8.2.5.14)
                        link.attributes["ref_ids"] = [note.id]
                        note.attributes.setdefault("ref_ids", []).append(link.id)

        # ---- D67: existing links whose internal destination is not in this document ------------------------
        if mode == "rebuild" and params.dead_links:
            annots_by_id = {a.id: a for pg in ir.pages for a in pg.annotations}
            for link in [e for e in ir.elements.values() if e.role == Role.LINK and e.source_adapter != self.name]:
                al = [annots_by_id[r.ref_id] for r in link.content if r.kind == "annotation" and r.ref_id in annots_by_id]
                if not al or any(a.generated or a.uri or a.subtype != "Link" or a.dest_resolves is not False
                                 or a.target_element_id for a in al):
                    continue
                parent = ir.elements.get(link.parent_id or "")
                if parent is None or link.children:
                    continue
                ltoks = [spans[r.ref_id] for r in sorted(link.content, key=lambda r: r.seq)
                         if r.kind == "span" and r.ref_id in spans]
                first = min((r.seq for r in link.content if r.kind == "span"), default=None)
                pre = [spans[r.ref_id] for r in sorted(parent.content, key=lambda r: r.seq)
                       if r.kind == "span" and r.ref_id in spans and first is not None and r.seq < first][-4:]
                hit = _dead_link_target(pre, ltoks, targets)
                if hit is not None:
                    kind, num, t = hit
                    for a in al:
                        a.target_page, a.target_xy = target_point(t)
                        a.target_element_id, a.nav_kind = t.id, "ref_existing"
                        if not (a.contents or "").strip():
                            a.contents = label(kind, num, t)
                    c["dead_link_retargeted"] += 1
                    ir.add_decision(stage="enrich", rule="nav.dead_link.retarget", outcome=t.id,
                                    reason=f"destination of the existing link is not in this document; its text names "
                                           f"{kind} {num}, which is here",
                                    features={"link": link.id, "text": link.text[:80], "annotations": [a.id for a in al]})
                    continue
                # no target here: a link that leads nowhere is removed, its text goes back to the paragraph
                parent.content.extend(r for r in link.content if r.kind != "annotation")
                parent.children = [x for x in parent.children if x != link.id]
                del ir.elements[link.id]
                for a in al:
                    a.removed = True
                c["dead_link_removed"] += 1
                ir.add_decision(stage="enrich", rule="nav.dead_link.remove", outcome="removed",
                                reason="the link's destination is not in this document (e.g. a named destination of the "
                                       "full book) and its text names no target here; the link does nothing, its text "
                                       "stays",
                                features={"link": link.id, "text": link.text[:80], "annotations": [a.id for a in al],
                                          "dest": al[0].dest})

        # ---- scan source elements ---------------------------------------------------
        for el in list(ir.elements.values()):
            if el.role not in SOURCE_ROLES or not el.content:
                continue
            toks = [spans[r.ref_id] for r in sorted(el.content, key=lambda r: r.seq)
                    if r.kind == "span" and r.ref_id in spans and not spans[r.ref_id].invisible]
            if not toks:
                continue
            # (1) TOC entries, line by line (structure analysis may merge several entries into one P):
            #     each entry line becomes one link to the heading with the same number or title
            if params.toc and el.id not in caption_ids:
                toc_hit = False
                for line in _lines(toks):
                    ltxt = " ".join(s.text for s in line)
                    m = TOC_LINE_RE.match(ltxt)
                    if not m or not (el.role == Role.TOCI or re.search(TOC_LEADER + "|…", ltxt)):
                        continue
                    num, title = m.group(1), m.group(2)
                    t = head_by_num.get(num) if num else None
                    t = t or head_by_title.get(_norm(title))
                    if t is not None and t.id != el.id and not any(s.id in used for s in line):
                        if mark_existing_toc_link(line, t):
                            toc_hit = True  # the TOC entry is handled; no cross-reference scan of it
                            continue
                        toc_hit = make_link(el, line, "toc", target=t) or toc_hit
                if toc_hit:
                    continue
            # (2) cross-references and URLs inside running text
            i = 0
            while i < len(toks):
                tok = toks[i]
                ref = _parse_reference(toks, i) if params.cross_references else None
                if ref is not None:
                    kind, num, ref_toks, j, core = ref
                    c["refs_found"] += 1
                    extra = _enumerated_numbers(toks, j)
                    if _range_context(toks, j):
                        c["range_reference"] += 1
                    elif _external_context(toks, j):
                        c["external_reference"] += 1  # "Kap. 7 des Antrags"
                    elif extra and any(n not in targets[kind] for n in extra):
                        c["external_reference"] += 1  # "Kap. 7 und 12" (no 12 here)
                    else:
                        t = targets[kind].get(num)
                        if t is None:
                            c["ambiguous_target" if num in ambiguous[kind] else "no_target"] += 1
                            if num not in ambiguous[kind]:
                                unresolved.append(f"{core} {num} (S. {tok.page + 1})")
                        elif t.id == el.id or el.id in (t.caption_id, t.caption_for) or \
                                (kind == "heading" and t.pages and t.pages[0] == tok.page and
                                 t.bbox is not None and t.bbox.intersection_area(tok.bbox) > 0):
                            c["self_reference"] += 1
                        elif not any(s.id in used for s in ref_toks):
                            make_link(el, ref_toks, kind, target=t, num=num)
                    i = j
                    continue
                if params.urls:
                    w = tok.text.strip().lstrip(LEAD_PUNCT).rstrip(TRAIL_PUNCT)
                    if URL_RE.match(w) and tok.id not in used:
                        url_toks, full, j, amb = _join_wrapped_url(toks, i, params.url_slug_hyphen, params.url_same_line)
                        if amb:
                            c["url_ambiguous_wrap"] += 1
                            unresolved_urls.append(f"{full[:80]} (S. {tok.page + 1})")
                        elif not any(s.id in used for s in url_toks):
                            make_link(el, url_toks, "url", uri=full if full.lower().startswith("http") else "https://" + full)
                            c["url_wrapped"] += int(len(url_toks) > 1)
                        i = j
                        continue
                    elif EMAIL_RE.match(w) and tok.id not in used:
                        make_link(el, [tok], "email", uri="mailto:" + w)
                i += 1

        if unresolved:
            ir.add_issue("enrich.nav_unresolved_reference",
                         f"{len(unresolved)} cross-references without a unique target, e.g. {unresolved[:5]}",
                         Severity.INFO, stage="enrich", requirement_ids=["OPE-07"])
        if unresolved_urls:
            ir.add_issue("enrich.nav_ambiguous_url_wrap",
                         f"{len(unresolved_urls)} URLs broken at a hyphen across lines were not linked (hyphen may be "
                         f"part of the URL or typographic hyphenation), e.g. {unresolved_urls[:3]}",
                         Severity.INFO, stage="enrich", requirement_ids=["OPE-07"])
        ir.add_decision(stage="enrich", rule="nav.links", outcome=f"{c['annotations']} links",
                        reason="plain-text references, TOC entries and URLs linked only to unique targets",
                        features={**c, "mode": mode})
        linked = c["heading"] + c["figure"] + c["table"] + c["toc"] + c["url"] + c["email"]
        summary = (f"links={linked} (refs: heading={c['heading']}, figure={c['figure']}, table={c['table']}; "
                   f"toc={c['toc']}, url={c['url']}, email={c['email']}); existing_toc_links_checked={c['toc_existing_checked']}, "
                   f"unresolved={c['no_target']}, "
                   f"ambiguous={c['ambiguous_target']}, external={c['external_reference']}, range={c['range_reference']}, "
                   f"already_linked={c['already_linked']}, "
                   f"mode={mode}")
        status = StageStatus.PARTIAL if c["skipped_rotated"] else StageStatus.OK
        return StageResult(ir=ir, status=status, summary=summary, counts=c)
