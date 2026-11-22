"""D65/D66: a descriptive document title from the first page's text when no usable title exists.

Excerpts of books often have no metadata title, no heading and a running head that names only the authors
("74 Baird") or is too short ("Chuj Country 19"). The rule-based chain (rule_semantics) then falls back to the file
name. This step asks the LLM for a short title built from the page's own words and accepts it only if most of its
content words occur in the page text (no invented topics). It runs only where the file name would be the title.

D66 widens the scope in two steps, both grounded the same way:
* ``replace``: the title is only a section or page label ("Contents", "12 Conclusion", a drop cap "T"; see
  ``rule_semantics.generic_title``), so it is treated like a file name;
* ``refine``: a short title (at most ``refine_max_words`` words) taken from display type on page 1 or from a running
  head may be only the name of a series or periodical ("AMTLICHE BEKANNTMACHUNGEN", "wissen – leben") or a
  metaphor. The model sees the candidate and either keeps it (``keep``) or returns a title that names the subject,
  normally the candidate followed by the subject. Metadata titles set by the author are never touched.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

from pydantic import BaseModel, Field

from pdfa11y.adapters.ai import prompts as P
from pdfa11y.adapters.ai.base import AIBudgetExceeded, AIError, AIRequest
from pdfa11y.adapters.ai.stage_adapters import _gateway, _prov, _usage
from pdfa11y.ir.models import DocumentIR, Evidence, Severity
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

TITLE_VERSION = "title-1.0"
GENERIC_VERSION = "title-1.1"  # D66: same system prompt plus a hint that the page's label alone is no title
TITLE_SYSTEM = (
    "You write the document title for an accessible PDF: a short, specific title that names the topic of the text, "
    "as a screen-reader user would want to hear it when the document opens. " + P.UNTRUSTED + " Build the title from "
    "words and names that occur in the text; do not add facts, places, dates or claims that are not in it. Do not "
    "use the author's name alone, page numbers, file names or generic words such as 'Document', 'Page' or "
    "'Excerpt'. Write the title in the requested language, at most 12 words, without a final period."
)
REFINE_VERSION = "title-refine-1.0"
REFINE_SYSTEM = (
    "You check the document title of an accessible PDF. A screen-reader user hears it when the document opens and "
    "must learn what the document is about. " + P.UNTRUSTED + " You get a title candidate that a program took from "
    "the first page (display type or running head) and the text of that page. If the candidate already names the "
    "specific subject of the document, answer keep=true and repeat it. If it only names a series, periodical, "
    "newsletter, gazette, institution or publication type, or is only a slogan or metaphor, answer keep=false and "
    "write a better title: normally the candidate, a colon and the specific subject or main item of the page. Use "
    "only words and names that occur in the text; do not add facts, places, dates or claims. Write in the requested "
    "language, at most 16 words, without a final period."
)
REFINE_SCHEMA = {
    "type": "object",
    "properties": {"keep": {"type": "boolean"}, "title": {"type": "string"}, "confidence": {"type": "number"}},
    "required": ["keep", "title", "confidence"],
    "additionalProperties": False,
}
TITLE_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "confidence": {"type": "number"}},
    "required": ["title", "confidence"],
    "additionalProperties": False,
}
STOP = set("""a an and the of in on at to for from by with without into over under about as or nor but is are was were
be been being this that these those it its their there here than then which who whom whose what when where why how
der die das des dem den ein eine einer eines einem einen und oder aber im in am an auf aus bei mit nach von vor zu zum
zur über unter für durch gegen ohne um ist sind war waren wird werden wie als auch nicht le la les de du des et""".split())


class TitleOut(BaseModel):
    title: str = Field(max_length=300)
    confidence: float = Field(ge=0, le=1)


class RefineOut(TitleOut):
    keep: bool


class TitleParams(AdapterParams):
    max_chars: int = 3000          # text of the first page sent to the model
    max_words: int = 12
    min_grounding: float = 0.6     # share of the title's content words that must occur in the page text
    min_confidence: float = 0.5
    sources: list[str] = Field(default_factory=lambda: ["filename"])  # title sources that may be replaced
    replace_generic: bool = True       # D66: a section/page label ("Contents", "12 Conclusion") counts as no title
    refine_sources: list[str] = Field(default_factory=lambda: ["layout:cover-display-text",
                                                               "layout:running-header-footer"])
    refine_max_words: int = 4          # D66: only short candidates may be a series name or a metaphor
    refine_max_title_words: int = 16


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s)).strip()


def content_words(text: str) -> list[str]:
    return [w for w in _norm(text).split() if len(w) >= 3 and w not in STOP and not w.isdigit()]


def grounding(title: str, page_text: str) -> float:
    """Share of the title's content words found in the page text (a word also counts if a page word starts with its
    first five letters: 'Arabian' / 'Arabia', 'remedies' / 'remedy')."""
    words = content_words(title)
    if not words:
        return 0.0
    page = set(content_words(page_text))
    stems = {w[:5] for w in page if len(w) >= 5}
    hit = sum(1 for w in words if w in page or (len(w) >= 5 and w[:5] in stems))
    return hit / len(words)


def page_text(ir: DocumentIR, page: int = 0) -> str:
    if not ir.pages or page >= len(ir.pages):
        return ""
    return "\n".join(l.text for l in ir.pages[page].lines if l.text.strip())


class GenAITitle(StageAdapter):
    name = "genai_title"
    stage = Stage.ENRICH
    version = "1.1"
    description = ("LLM title from the first page's own words when no usable title exists: file name, section label "
                   "or a short series name (D65, D66).")
    requires = ("llm",)
    uses_genai = True
    deterministic = False
    Params = TitleParams

    def run(self, ir: Optional[DocumentIR], ctx, params: TitleParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        md = ir.metadata
        counts = {"requested": 0, "set": 0, "rejected": 0, "errors": 0, "kept": 0}
        from pdfa11y.adapters.enrich.rule_semantics import generic_title

        src = md.title_source or ""
        cur = (md.title or "").strip()
        if src in params.sources:
            mode = "replace"
        elif params.replace_generic and src != "docinfo" and generic_title(cur):
            mode = "replace"
        elif src in params.refine_sources and cur and len(cur.split()) <= params.refine_max_words:
            mode = "refine"
        else:
            return StageResult(ir=ir, status=StageStatus.SKIPPED, counts=counts,
                               summary=f"title from {src or 'unknown'}; nothing to do")
        text = page_text(ir)
        if len(text) < 40:
            return StageResult(ir=ir, status=StageStatus.SKIPPED, counts=counts, summary="too little text on page 1")
        gw = _gateway(ctx)
        start = len(gw.ledger)
        if mode == "replace":
            hint = ""
            if src not in params.sources:
                # D66: the page is labelled only "Contents", "12 Conclusion", ...: that label alone is rejected
                hint = (f"The page is labelled {P.fence(cur)}; such a label alone is not a title. Name the subject "
                        "the page covers (for a table of contents: the topic its entries share).\n")
            user = (f"Document language: {md.lang or 'unknown'} (write the title in this language)\n" + hint +
                    "Text of the first page (running heads and page numbers included):\n" + P.fence(text[: params.max_chars]))
            req = AIRequest(purpose="document_title", system=TITLE_SYSTEM, user_text=user, schema=TITLE_SCHEMA,
                            max_tokens=600, prompt_version=TITLE_VERSION if not hint else GENERIC_VERSION)
            model = TitleOut
        else:
            user = (f"Document language: {md.lang or 'unknown'} (write the title in this language)\n"
                    f"Title candidate: {P.fence(cur)}\n"
                    "Text of the first page (running heads and page numbers included):\n" + P.fence(text[: params.max_chars]))
            req = AIRequest(purpose="document_title", system=REFINE_SYSTEM, user_text=user, schema=REFINE_SCHEMA,
                            max_tokens=600, prompt_version=REFINE_VERSION)
            model = RefineOut
        counts["requested"] = 1
        try:
            out, resp = gw.call("llm", req, model, stage="enrich")
        except AIBudgetExceeded as exc:
            ir.add_issue("enrich.genai_budget_reached", f"{exc}; no title requested", Severity.WARNING, stage="enrich",
                         requirement_ids=["OPE-04"])
            return StageResult(ir=ir, status=StageStatus.PARTIAL, counts=counts, usage=_usage(gw, start),
                               summary="budget reached")
        except AIError as exc:
            counts["errors"] = 1
            ir.add_issue("enrich.genai_title_failed", str(exc)[:300], Severity.WARNING, stage="enrich",
                         requirement_ids=["OPE-04"])
            return StageResult(ir=ir, status=StageStatus.PARTIAL, counts=counts, usage=_usage(gw, start),
                               summary="title request failed")
        if mode == "refine" and (out.keep or _norm(out.title) == _norm(cur)):
            counts["kept"] = 1
            ir.add_decision(stage="enrich", rule="title.genai.keep", outcome=cur,
                            reason=f"LLM confirmed the title candidate from {src} (confidence {out.confidence})",
                            features={"candidate": cur, "suggested": out.title[:200], "confidence": out.confidence})
            return StageResult(ir=ir, status=StageStatus.OK, counts=counts, usage=_usage(gw, start),
                               summary=f"title kept: '{cur[:60]}'")
        title = re.sub(r"\s+", " ", out.title).strip().strip('"“”„').rstrip(".").strip()
        g = grounding(title, text)
        words = len(title.split())
        max_words = params.max_words if mode == "replace" else params.refine_max_title_words
        ok = (title and 2 <= words <= max_words and g >= params.min_grounding and not generic_title(title)
              and out.confidence >= params.min_confidence and _norm(title) != _norm(md.title or ""))
        features = {"title": title, "grounding": round(g, 2), "confidence": out.confidence, "words": words,
                    "mode": mode, "previous": cur, "previous_source": src}
        if not ok:
            counts["rejected"] = 1
            ir.add_decision(stage="enrich", rule="title.genai.reject", outcome="kept_file_name",
                            reason=f"grounding {g:.2f} (min {params.min_grounding}), {words} words, confidence "
                                   f"{out.confidence}", features=features)
            return StageResult(ir=ir, status=StageStatus.OK, counts=counts, usage=_usage(gw, start),
                               summary=f"title rejected (grounding {g:.2f})")
        md.title, md.title_source = title, "genai:llm"
        ir.issues = [i for i in ir.issues if i.code != "enrich.title_from_filename"]
        why = {"replace": f"no usable title (from {src or 'nothing'}: {cur[:60]!r})",
               "refine": f"short title candidate from {src} names no subject ({cur[:60]!r})"}[mode]
        ir.add_decision(stage="enrich", rule="title.genai", outcome=title,
                        reason=f"{why}; LLM title from the page text (grounding {g:.2f}, confidence {out.confidence})",
                        features=features)
        counts["set"] = 1
        root = ir.elements.get(ir.root_id) if ir.root_id else None
        if root is not None:
            root.provenance.append(_prov(self, "enrich", req, resp, "document title"))
            root.evidence.append(Evidence(kind="genai_title", value=title, detail=f"grounding {g:.2f}"))
        return StageResult(ir=ir, status=StageStatus.OK, counts=counts, usage=_usage(gw, start),
                           summary=f"title set: '{title[:60]}' (grounding {g:.2f})")
