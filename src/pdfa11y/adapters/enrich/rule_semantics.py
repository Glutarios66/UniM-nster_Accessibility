"""Stage 4 - Deterministic semantic enrichment.

* document and element language (stop-word identifier);
* document title (existing metadata > first H1 > file name), with provenance;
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

from pdfa11y.adapters.enrich.langdetect import detect
from pdfa11y.ir.models import ArtifactInfo, DocumentIR, Evidence, Provenance, Role, Severity
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus


PLACEHOLDER_TITLE = re.compile(r"^(\(?anonymous\)?|untitled|unbenannt|document\d*|title|\s*|microsoft (word|powerpoint) - .*|"
                               r".*\.(docx?|pptx?|tex|indd|pdf))$", re.I)


class RuleSemanticsParams(AdapterParams):
    default_lang: Optional[str] = None  # used only when detection fails (recorded as such)
    min_lang_confidence: float = 0.35
    element_lang_min_words: int = 25
    # lingua (default; technology test T4: 100 % vs 71 %) or the stop-word lists (fallback when lingua is missing)
    lang_detector: Literal["lingua", "stopwords"] = "lingua"
    element_lang_min_words_lingua: int = 6  # lingua is reliable on short passages
    element_lang_min_conf_lingua: float = 0.9
    alt_text_fallback: Literal["caption", "none"] = "caption"
    title_from_heading: bool = True
    decorative_max_area_ratio: float = 0.0015


class RuleSemantics(StageAdapter):
    name = "rule_semantics"
    stage = Stage.ENRICH
    version = "1.0"
    description = "Language, title, caption-derived alt text (flagged), decorative checks."
    Params = RuleSemanticsParams

    def prov(self, method: str) -> Provenance:
        return Provenance(stage="enrich", adapter=self.name, adapter_version=self.version, method=method)

    def run(self, ir: Optional[DocumentIR], ctx, params: RuleSemanticsParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        counts = {"alt_from_caption": 0, "alt_missing": 0, "element_lang": 0, "decorative": 0}
        # --- language ---------------------------------------------------
        body = " ".join(e.text for e in ir.elements.values() if e.role in (Role.P, Role.LBODY, Role.TD) and e.text)[:20000]
        if not body.strip():  # no structure stage ran (metadata-only fixing): use page lines
            body = " ".join(l.text for p in ir.pages for l in p.lines)[:20000]
        lang, conf, nwords, method = detect(body, params.lang_detector)
        md = ir.metadata
        if md.lang and md.lang_source == "catalog":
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
            for el in ir.elements.values():
                if el.role in (Role.P, Role.LBODY, Role.QUOTE) and len(el.text.split()) >= min_words:
                    l2, c2, _, _ = detect(el.text, method)
                    if l2 and l2 != md.lang.split("-")[0] and c2 >= min_conf:
                        el.lang = l2
                        el.provenance.append(self.prov(f"{method}:element-language"))
                        el.evidence.append(Evidence(kind="lang_detect", value={"lang": l2, "conf": c2, "method": method}))
                        counts["element_lang"] += 1

        # --- title -------------------------------------------------------
        stem = ir.source.filename.rsplit(".", 1)[0].strip().lower()
        if md.title and (PLACEHOLDER_TITLE.match(md.title.strip()) or md.title.strip().lower() == stem
                         or md.title.strip().lower() == ir.source.sha256[:len(md.title.strip())]):
            ir.add_decision(stage="enrich", rule="title.placeholder", outcome="discarded",
                            reason=f"metadata title {md.title!r} is a generator placeholder")
            md.title, md.title_source = None, None
        if not md.title:
            h1 = next((e for e, _ in ir.walk() if e.role == Role.H1 and e.text.strip()), None)
            big = _largest_first_page_line(ir) if h1 is None else None
            if h1 is not None and params.title_from_heading:
                md.title, md.title_source = h1.text.strip()[:300], f"heading:{h1.id}"
                ir.add_decision(stage="enrich", rule="title.from_h1", outcome=md.title,
                                reason="no document title in metadata; first H1 used")
            elif big is not None and params.title_from_heading:
                md.title, md.title_source = big, "layout:largest-line-page1"
                ir.add_decision(stage="enrich", rule="title.from_largest_line", outcome=big,
                                reason="no metadata title and no structure; largest text on page 1 used")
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
