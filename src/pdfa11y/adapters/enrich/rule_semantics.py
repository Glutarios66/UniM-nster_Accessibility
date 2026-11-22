"""Stage 4 - Deterministic semantic enrichment.

* document and element language (stop-word identifier);
* document title (existing metadata > cover display text > first H1 > largest line on page 1 > running header or
  footer (D57) > a section label such as "Contents" (D66) > file name), with provenance;
* figure alternative text policy (no invented descriptions: the deterministic
  baseline can only *derive* alt text from an associated caption, flagged as
  needing review; otherwise the gap is reported);
* decorative-figure verification (very small / repeated images -> artifact);
* table header semantics are already set by the structure stage, this stage
  only checks consistency.
"""

from __future__ import annotations

import re
from typing import Literal, Optional

from pdfa11y.adapters.enrich.langdetect import detect, overrides_catalog
from pdfa11y.ir.models import ArtifactInfo, DocumentIR, Element, Evidence, Provenance, Role, Severity
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus


PLACEHOLDER_TITLE = re.compile(r"^(\(?anonymous\)?|untitled|unbenannt|document\d*|title|\s*|microsoft (word|powerpoint) - .*|"
                               r".*\.(docx?|pptx?|tex|indd|pdf))$", re.I)
# D71: an identifier written by a scanner or copier as the title ("S25C-0i25052715100", "SCAN_20250527_1015",
# "IMG_4711", "DOC000123"): one token without spaces that holds a run of at least 6 digits or is a scan/image name
DEVICE_TITLE = re.compile(r"^(?=\S*\d{6,})[\w.+#-]{8,}$|^(?:scan|img|image|dsc|doc|bild|kopie|copy)[\s_-]*\d[\w.-]*$", re.I)
# D66: a section or page label names no topic ("Contents", "12 Conclusion", "Chapter 2"): such a candidate is used
# only when nothing better exists, and the GenAI title step (D65) may replace it. Compared without spaces and
# numbering, so that glued text ("Tableofcontents") and "4. Introduction" match as well.
GENERIC_TITLE_WORDS = {
    "contents", "tableofcontents", "content", "inhalt", "inhaltsverzeichnis", "index", "register", "sachregister",
    "bibliography", "literatur", "literaturverzeichnis", "references", "reference", "notes", "endnotes", "anmerkungen",
    "fussnoten", "fußnoten", "acknowledgments", "acknowledgements", "danksagung", "preface", "foreword", "vorwort",
    "introduction", "einleitung", "einführung", "conclusion", "conclusions", "fazit", "schluss", "schlusswort",
    "summary", "zusammenfassung", "abstract", "appendix", "anhang", "glossary", "glossar", "epilogue", "prologue",
    "epilog", "prolog", "listoffigures", "listoftables", "abbildungsverzeichnis", "tabellenverzeichnis", "chapter",
    "kapitel", "part", "teil", "section", "abschnitt", "page", "seite"}
_TITLE_NUMBERING = re.compile(r"^(?:(?:chapter|kapitel|part|teil|section|abschnitt)\s+)?(?:[ivxlc]+|\d+(?:\.\d+)*)[.:)]?\s+",
                              re.I)


def generic_title(text: Optional[str]) -> bool:
    """D66: True for a title that is only a section/page label, a number or a single letter (drop cap)."""
    t = re.sub(r"\s+", " ", (text or "").replace("\ufffd", "")).strip()
    if sum(c.isalpha() for c in t) <= 2:
        return True
    rest = _TITLE_NUMBERING.sub("", t).strip(" .:–—-")
    key = re.sub(r"[^a-zäöüß]", "", rest.lower())
    key = re.sub(r"(?:[ivxlc]+|\d+)$", "", key) if key not in GENERIC_TITLE_WORDS else key
    return not key or key in GENERIC_TITLE_WORDS


def clean_title(text: str) -> str:
    """Title text without replacement characters (U+FFFD, "(cid:n)") and with single spaces (D66)."""
    t = re.sub(r"\(cid:\d+\)", "", text.replace("\ufffd", ""))
    return re.sub(r"\s+", " ", t).strip(" \t–—-:")


class RuleSemanticsParams(AdapterParams):
    default_lang: Optional[str] = None  # used only when detection fails (recorded as such)
    min_lang_confidence: float = 0.35
    element_lang_min_words: int = 25
    # lingua (default; technology test T4: 100 % vs 71 %) or the stop-word lists (fallback when lingua is missing)
    lang_detector: Literal["lingua", "stopwords"] = "lingua"
    element_lang_min_words_lingua: int = 6  # lingua is reliable on short passages
    element_lang_min_conf_lingua: float = 0.9
    # D37: a catalog /Lang whose primary language the running text clearly contradicts is replaced
    correct_catalog_lang: bool = True
    catalog_lang_min_conf: float = 0.9
    catalog_lang_min_words: int = 50
    # D33: a paragraph whose lines are in different languages gets Span children with /Lang (line-wise detection)
    split_mixed_languages: bool = True
    line_lang_min_words: int = 4
    alt_text_fallback: Literal["caption", "none"] = "caption"
    title_from_heading: bool = True
    # D57: text of a running header/footer as title before the file-name fallback
    title_from_running_text: bool = True
    decorative_max_area_ratio: float = 0.0015


class RuleSemantics(StageAdapter):
    name = "rule_semantics"
    stage = Stage.ENRICH
    version = "1.0"
    description = "Language, title, caption-derived alt text (flagged), decorative checks."
    Params = RuleSemanticsParams

    def prov(self, method: str) -> Provenance:
        return Provenance(stage="enrich", adapter=self.name, adapter_version=self.version, method=method)

    def _split_languages(self, ir: DocumentIR, el: Element, doc_lang: str, params: RuleSemanticsParams, line_of: dict,
                         span_idx: dict, counts: dict) -> bool:
        """D33: lines of one paragraph in different languages (e.g. "Deutsch: … / English: … / Türkçe: …").

        Lines are detected one by one (lingua, >= ``line_lang_min_words`` words, confidence >= the element threshold);
        an undecided line joins the run before it. Only if >= 2 runs in different languages are each confirmed as a
        whole (same language, >= ``line_lang_min_words`` words, confidence >= the threshold) does the paragraph get the
        language of its longest run and every other run a Span child with /Lang. Otherwise nothing changes here.
        """
        if el.lang or el.existing_objgen is not None:  # an author's /Lang or an adopted element stays as it is
            return False
        refs = sorted((r for r in el.content if r.kind == "span" and r.ref_id in span_idx), key=lambda r: r.seq)
        lines: list[tuple[tuple, list]] = []
        for r in refs:
            key = line_of.get(r.ref_id)
            if lines and lines[-1][0] == key:
                lines[-1][1].append(r)
            else:
                lines.append((key, [r]))
        if len(lines) < 2:
            return False
        conf_min = params.element_lang_min_conf_lingua

        def lang_of(rs) -> tuple:
            text = " ".join(span_idx[r.ref_id].text for r in rs)
            l, c, n, _ = detect(text, "lingua")
            return (l if (l and c >= conf_min and n >= params.line_lang_min_words) else None), c
        runs: list[list] = []  # [lang, refs]
        for _, rs in lines:
            lang, _ = lang_of(rs)
            if runs and (lang is None or lang == runs[-1][0]):
                runs[-1][1].extend(rs)
            elif runs and runs[-1][0] is None:
                runs[-1][0] = lang
                runs[-1][1].extend(rs)
            else:
                runs.append([lang, list(rs)])
        if len({r[0] for r in runs if r[0]}) < 2:
            return False
        for run in runs:
            lang, _ = lang_of(run[1])
            if run[0] is None or lang != run[0]:
                return False
        size: dict[str, int] = {}
        for lang, rs in runs:  # the paragraph takes the language with the most text over all its runs
            size[lang] = size.get(lang, 0) + sum(len(span_idx[x.ref_id].text) for x in rs)
        main = max(size, key=lambda k: size[k])
        base = doc_lang.split("-")[0].lower()
        if main != base:
            el.lang = main
        moved = 0
        for k, (lang, rs) in enumerate(runs):
            if lang == main:
                continue
            ids = {r.ref_id for r in rs}
            el.content = [r for r in el.content if not (r.kind == "span" and r.ref_id in ids)]
            sp = Element(id=f"{el.id}-lang{k}", role=Role.SPAN, parent_id=el.id, source_adapter=self.name, lang=lang,
                         content=list(rs), pages=sorted({r.page for r in rs}),
                         text=" ".join(span_idx[r.ref_id].text for r in rs),
                         provenance=[self.prov("lingua:line-language-run")],
                         evidence=[Evidence(kind="lang_detect", value={"lang": lang, "level": "line run"})])
            ir.elements[sp.id] = sp
            el.children.append(sp.id)
            moved += 1
        el.provenance.append(self.prov("lingua:mixed-language-paragraph"))
        ir.add_decision(stage="enrich", rule="lang.mixed_paragraph", outcome=",".join(r[0] for r in runs),
                        reason=f"line-wise detection: {len(runs)} runs; paragraph '{main}', {moved} Span with /Lang",
                        features={"element": el.id})
        counts["element_lang"] = counts.get("element_lang", 0) + moved + (1 if main != base else 0)
        counts["mixed_language_paragraphs"] = counts.get("mixed_language_paragraphs", 0) + 1
        return True

    def run(self, ir: Optional[DocumentIR], ctx, params: RuleSemanticsParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        counts = {"alt_from_caption": 0, "alt_missing": 0, "element_lang": 0, "decorative": 0}
        # --- language ---------------------------------------------------
        body = " ".join(e.text for e in ir.elements.values() if e.role in (Role.P, Role.LBODY, Role.TD) and e.text)[:20000]
        if not body.strip():  # no structure stage ran (metadata-only fixing): use page lines
            body = " ".join(l.text for p in ir.pages for l in p.lines)[:20000]
        lang, conf, nwords, method = detect(body, params.lang_detector)
        md = ir.metadata
        if (md.lang and md.lang_source == "catalog" and params.correct_catalog_lang
                and overrides_catalog(md.lang, lang, conf, nwords, method, params.catalog_lang_min_conf,
                                      params.catalog_lang_min_words)):
            old = md.lang
            md.lang, md.lang_source, md.lang_confidence = lang, f"detected:{method}:catalog_contradicted", conf
            ir.add_decision(stage="enrich", rule="lang.catalog_corrected", outcome=lang,
                            reason=f"catalog /Lang={old} contradicted by the running text ({method} {conf} over "
                                   f"{nwords} words)", features={"old": old, "confidence": conf, "words": nwords})
            ir.add_issue("enrich.lang_catalog_corrected", f"catalog /Lang={old} replaced by '{lang}': the text is "
                         f"'{lang}' ({method} confidence {conf}, {nwords} words)", Severity.INFO, stage="enrich",
                         requirement_ids=["UND-01"])
        elif md.lang and md.lang_source == "catalog":
            if lang and conf >= params.min_lang_confidence and md.lang.split("-")[0].lower() != lang:
                ir.add_issue("enrich.lang_conflict", f"catalog /Lang={md.lang} but text looks like '{lang}' (conf {conf})",
                             Severity.WARNING, stage="enrich", requirement_ids=["UND-01"])
            ir.add_decision(stage="enrich", rule="lang.keep_existing", outcome=md.lang,
                            reason="existing catalog /Lang retained", features={"detected": lang, "confidence": conf})
        elif lang and conf >= params.min_lang_confidence:
            md.lang, md.lang_source, md.lang_confidence = lang, f"detected:{method}", conf
            ir.add_decision(stage="enrich", rule="lang.detect", outcome=lang, reason=f"{method} over {nwords} words",
                            features={"confidence": conf})
        elif lang and nwords >= 8 and conf > 0:
            md.lang, md.lang_source, md.lang_confidence = lang, f"detected:{method}:low-confidence", conf
            ir.add_decision(stage="enrich", rule="lang.detect_low_confidence", outcome=lang,
                            reason=f"short text ({nwords} words); best {method} match used", features={"confidence": conf})
            ir.add_issue("enrich.lang_low_confidence", f"language '{lang}' detected with low confidence {conf}",
                         Severity.WARNING, stage="enrich", requirement_ids=["UND-01"])
        elif params.default_lang:
            md.lang, md.lang_source, md.lang_confidence = params.default_lang, "config:default_lang", None
            ir.add_decision(stage="enrich", rule="lang.default", outcome=params.default_lang, fallback=True,
                            reason="detection inconclusive; configured default used", features={"confidence": conf})
        else:
            ir.add_issue("enrich.lang_unknown", "document language could not be determined", Severity.ERROR,
                         stage="enrich", requirement_ids=["UND-01"])
        if md.lang:
            min_words, min_conf = ((params.element_lang_min_words_lingua, params.element_lang_min_conf_lingua)
                                   if method == "lingua" else (params.element_lang_min_words, 0.6))
            line_of = {sid: (p.index, k) for p in ir.pages for k, line in enumerate(p.lines) for sid in line.span_ids}
            span_idx = ir.span_index()
            for el in list(ir.elements.values()):
                if el.role in (Role.P, Role.LBODY, Role.QUOTE) and len(el.text.split()) >= min_words:
                    if params.split_mixed_languages and method == "lingua" and \
                            self._split_languages(ir, el, md.lang, params, line_of, span_idx, counts):
                        continue
                    l2, c2, _, _ = detect(el.text, method)
                    if l2 and l2 != md.lang.split("-")[0] and c2 >= min_conf:
                        el.lang = l2
                        el.provenance.append(self.prov(f"{method}:element-language"))
                        el.evidence.append(Evidence(kind="lang_detect", value={"lang": l2, "conf": c2, "method": method}))
                        counts["element_lang"] += 1

        # --- title -------------------------------------------------------
        stem = ir.source.filename.rsplit(".", 1)[0].strip().lower()
        if md.title and (PLACEHOLDER_TITLE.match(md.title.strip()) or DEVICE_TITLE.match(md.title.strip())
                         or md.title.strip().lower() == stem
                         or md.title.strip().lower() == ir.source.sha256[:len(md.title.strip())]):
            ir.add_decision(stage="enrich", rule="title.placeholder", outcome="discarded",
                            reason=f"metadata title {md.title!r} is a generator placeholder")
            md.title, md.title_source = None, None
        generic_fallback: Optional[tuple[str, str, str, str]] = None  # D66: (title, source, rule, reason)
        if not md.title and params.title_from_heading:
            cover = cover_title(ir)  # D35: display type on page 1 (magazines, brochures)
            cover = clean_title(cover) if cover else cover
            if cover and generic_title(cover):
                generic_fallback = (cover[:300], "layout:cover-display-text", "title.from_cover",
                                    "dominant display text on page 1 is only a section label (D66)")
            elif cover:
                md.title, md.title_source = cover[:300], "layout:cover-display-text"
                ir.add_decision(stage="enrich", rule="title.from_cover", outcome=md.title,
                                reason="no metadata title; dominant display text on page 1 (+ adjacent subtitle)")
        if not md.title:
            h1s = [e for e, _ in ir.walk() if e.role == Role.H1 and clean_title(e.text)]
            h1 = next(iter(h1s), None)
            if h1 is not None and not _coherent_heading(ir, h1):
                ir.add_decision(stage="enrich", rule="title.h1_rejected", outcome=h1.text.strip()[:120],
                                reason="first H1 mixes text of very different sizes (combined fragments); not used")
                h1 = None
            if h1 is not None and generic_title(h1.text):
                # D66: "12 Conclusion", "Contents": a later H1 that names a topic is preferred
                generic_fallback = generic_fallback or (clean_title(h1.text)[:300], f"heading:{h1.id}", "title.from_h1",
                                                        "first H1 is only a section label (D66)")
                h1 = next((e for e in h1s[1:] if not generic_title(e.text) and _coherent_heading(ir, e)), None)
            big = _largest_first_page_line(ir) if h1 is None else None
            big = clean_title(big) if big else big
            if big and generic_title(big):
                generic_fallback = generic_fallback or (big[:300], "layout:largest-line-page1", "title.from_largest_line",
                                                        "largest text on page 1 is only a section label (D66)")
                big = None
            if h1 is not None and params.title_from_heading:
                md.title, md.title_source = clean_title(h1.text)[:300], f"heading:{h1.id}"
                ir.add_decision(stage="enrich", rule="title.from_h1", outcome=md.title,
                                reason="no document title in metadata; first H1 used")
            elif big and params.title_from_heading:
                md.title, md.title_source = big, "layout:largest-line-page1"
                ir.add_decision(stage="enrich", rule="title.from_largest_line", outcome=big,
                                reason="no metadata title and no structure; largest text on page 1 used")
            elif params.title_from_running_text and (running := running_title(ir)) is not None:
                md.title, md.title_source = running, "layout:running-header-footer"
                ir.add_decision(stage="enrich", rule="title.from_running_text", outcome=running,
                                reason="no metadata title, heading or display text; text of a running header or footer "
                                       "(an Artifact on at least half of the pages) used")
            elif generic_fallback is not None:
                md.title, md.title_source, rule, why = generic_fallback
                ir.add_decision(stage="enrich", rule=rule, outcome=md.title, fallback=True,
                                reason=f"{why}; used because nothing more specific exists (better than the file name)")
            else:
                stem = ir.source.filename.rsplit(".", 1)[0].replace("_", " ").strip()
                md.title, md.title_source = stem, "filename"
                ir.add_decision(stage="enrich", rule="title.from_filename", outcome=stem, fallback=True,
                                reason="no metadata title and no H1; file name used (low quality)")
                ir.add_issue("enrich.title_from_filename", "title derived from file name", Severity.WARNING,
                             stage="enrich", requirement_ids=["OPE-04"])

        # --- figures -----------------------------------------------------
        graphics = ir.graphic_index()
        for el in list(ir.elements.values()):
            if el.role != Role.FIGURE:
                continue
            page = ir.pages[el.pages[0]] if el.pages else None
            if page is not None and el.bbox is not None:
                ratio = el.bbox.area / max(page.width * page.height, 1)
                only_graphics = all(r.kind == "graphic" for r in el.content)
                if ratio < params.decorative_max_area_ratio and only_graphics and not el.caption_id and not el.alt:
                    el.role = Role.ARTIFACT
                    el.artifact = ArtifactInfo(type="Layout", reason=f"tiny image ({ratio:.4%} of page) without caption")
                    el.decorative = True
                    el.reading_order = None
                    el.provenance.append(self.prov("rule:decorative-tiny-image"))
                    counts["decorative"] += 1
                    _detach_to_root(ir, el.id)
                    continue
            if el.alt:
                continue
            cap = ir.elements.get(el.caption_id) if el.caption_id else None
            if cap is not None and cap.text and params.alt_text_fallback == "caption":
                el.alt = cap.text.strip()
                el.confidence = min(el.confidence, 0.4)
                el.needs_review = True
                el.attributes["alt_source"] = "caption"
                el.provenance.append(self.prov("rule:alt-from-caption"))
                el.evidence.append(Evidence(kind="alt_from_caption", value=cap.id,
                                            detail="caption text reused as alternative text; not a visual description"))
                counts["alt_from_caption"] += 1
            else:
                counts["alt_missing"] += 1
                ir.add_issue("enrich.alt_missing", f"figure {el.id} has no alternative text (no caption; GenAI or manual "
                             "input required)", Severity.ERROR, stage="enrich", element_id=el.id,
                             page=el.pages[0] if el.pages else None, requirement_ids=["PER-01", "PER-02"])
        _ = graphics
        return StageResult(ir=ir, status=StageStatus.OK, counts=counts,
                           summary=f"lang={md.lang} ({md.lang_source}), title_source={md.title_source}, "
                                   f"alt_from_caption={counts['alt_from_caption']}, alt_missing={counts['alt_missing']}")


def _body_size(ir: DocumentIR) -> float:
    sizes = sorted(l.font_size for p in ir.pages for l in p.lines if l.font_size)
    return sizes[len(sizes) // 2] if sizes else 10.0


def _join_display(spans) -> str:
    """Join display spans in content order; a hyphen at the end of a span before a letter is a line-break hyphen."""
    out = ""
    for s in spans:
        t = s.text.strip()
        if not t:
            continue
        if out.endswith("-") and t[:1].isalpha():
            out = out[:-1] + t
        else:
            out = f"{out} {t}" if out else t
    return " ".join(out.split())


def cover_title(ir: DocumentIR, factor: float = 1.8, max_words: int = 20) -> Optional[str]:
    """D35: title of a cover page set in display type.

    The spans of page 1 within 15 % of the largest font size form the title if that size is >= ``factor`` x the
    body size; they are joined in content order. The next size class (>= 1.3 x body) is added as subtitle when it
    lies within 1.5 x the title size of the title. None when page 1 has no such dominant display text."""
    if not ir.pages:
        return None
    spans = [s for s in ir.pages[0].spans if s.text.strip() and not s.invisible and (s.font_size or 0) > 0]
    if not spans:
        return None
    body = _body_size(ir)
    key = lambda s: (s.op_index, s.char_start)  # noqa: E731
    top = max(s.font_size for s in spans)
    title = sorted((s for s in spans if s.font_size >= 0.85 * top), key=key)
    if sum(c.isalpha() for s in title for c in s.text) <= 1:
        # D66: a drop cap ("T" of "This collection ...", 01030000000007.pdf) is the largest text but no title: the
        # next size class is taken
        spans = [s for s in spans if s.font_size < 0.85 * top]
        if not spans:
            return None
        top = max(s.font_size for s in spans)
        title = sorted((s for s in spans if s.font_size >= 0.85 * top), key=key)
    if top < factor * body:
        return None
    rest = [s for s in spans if s.font_size < 0.85 * top and s.font_size >= 1.3 * body]
    text = _join_display(title)
    if rest:
        sub_size = max(s.font_size for s in rest)
        sub = sorted((s for s in rest if s.font_size >= 0.85 * sub_size), key=key)
        tb = title[0].bbox
        for s in title[1:]:
            tb = tb.union(s.bbox)
        near = [s for s in sub if max(s.bbox.x0 - tb.x1, tb.x0 - s.bbox.x1, s.bbox.y0 - tb.y1, tb.y0 - s.bbox.y1)
                <= 1.5 * top]
        if near and len(near) == len(sub):
            text = f"{text} – {_join_display(sub)}"
    if not text or len(text.split()) > max_words or not any(c.isalpha() for c in text):
        return None
    return text


RUNNING_NOISE = re.compile(r"©|\(c\)|copyright|https?://|www\.|\S+@\S+|\bseite\b|\bpage\b|\bpp?\.\s*\d|"
                           r"\bkapitel\b|\bchapter\b|\babschnitt\b|\bsection\b|\d{1,2}[./]\d{1,2}[./]\d{2,4}", re.I)
AUTHOR_HEAD = re.compile(r"[A-ZÀ-Ý][\w'’.-]*(?:\s+(?:and|&|und)\s+[A-ZÀ-Ý][\w'’.-]*|\s+et\s+al\.?)")
EDGE_NUMBER = re.compile(r"^[\s\d|–—\-·•/]+|[\s\d|–—\-·•/]+$")


def running_title(ir: DocumentIR, min_words: int = 3, max_words: int = 20, min_share: float = 0.5) -> Optional[str]:
    """D57: the text of a running header or footer as the document title.

    Candidates are Pagination Artifacts (header/footer band, or text the author marked as artifact inside a form
    near the page edge). Per artifact the glyph text is joined in content order with word spaces at gaps, leading and
    trailing numbers (page numbers) are removed, and the result is kept if it has ``min_words``-``max_words`` words
    and is not a copyright line, URL, e-mail address, date or page/chapter label. The most frequent candidate wins if
    it appears on at least ``min_share`` of the pages (ties: the header). None otherwise. ``min_words`` 4 → 3 since D58
    (a three-word book or report name such as "Behavioral Economics Practicum")."""
    from pdfa11y.adapters.enrich.word_spaces import spaced_text

    if not ir.pages:
        return None
    idx = ir.span_index()
    pages: dict[str, set[int]] = {}
    text_of: dict[str, str] = {}
    header: dict[str, bool] = {}
    for e in ir.elements.values():
        if e.role != Role.ARTIFACT or e.artifact is None or e.artifact.type != "Pagination":
            continue
        spans = sorted((idx[r.ref_id] for r in e.content if r.kind == "span" and r.ref_id in idx
                        and not idx[r.ref_id].invisible), key=lambda s: (s.page, s.op_index, s.char_start))
        for page in sorted({s.page for s in spans}):
            text = " ".join(spaced_text([s for s in spans if s.page == page]).split())
            text = EDGE_NUMBER.sub("", clean_title(text)).strip()  # D66: "From Cradle to Grave \ufffd"
            words = text.split()
            if AUTHOR_HEAD.fullmatch(text):
                continue  # D64: "Al-Ogayyel and Oskay", "Smith et al.": the verso running head names the authors
            if not (min_words <= len(words) <= max_words) or RUNNING_NOISE.search(text) \
                    or sum(c.isalpha() for c in text) < 0.6 * len(text.replace(" ", "")):
                continue
            key = re.sub(r"\d+", "#", text.lower())
            pages.setdefault(key, set()).add(page)
            text_of.setdefault(key, text)
            header[key] = header.get(key, False) or e.artifact.subtype == "Header"
    if not pages:
        return None
    best = max(pages, key=lambda k: (len(pages[k]), header[k]))
    if len(pages[best]) < min_share * len(ir.pages):
        return None
    return text_of[best][:300]


def _coherent_heading(ir: DocumentIR, el) -> bool:
    """False if the heading combines text of very different sizes (fragments joined by layout analysis)."""
    idx = ir.span_index()
    sizes = [idx[r.ref_id].font_size for r in el.content if r.kind == "span" and r.ref_id in idx
             and idx[r.ref_id].font_size]
    return not sizes or max(sizes) <= 1.5 * min(sizes)


def _largest_first_page_line(ir: DocumentIR) -> Optional[str]:
    if not ir.pages or not ir.pages[0].lines:
        return None
    sizes = sorted(l.font_size for p in ir.pages for l in p.lines)
    body = sizes[len(sizes) // 2]
    cands = [l for l in ir.pages[0].lines if l.font_size >= 1.3 * body and len(l.text) > 3]
    if not cands:
        return None
    top = max(c.font_size for c in cands)
    return " ".join(l.text for l in cands if l.font_size == top)[:300]


def _detach_to_root(ir: DocumentIR, eid: str) -> None:
    el = ir.elements[eid]
    if el.parent_id and el.parent_id != ir.root_id:
        par = ir.elements[el.parent_id]
        par.children.remove(eid)
        el.parent_id = ir.root_id
        ir.elements[ir.root_id].children.append(eid)
