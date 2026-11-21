"""D58: a single header/footer line "running title + page number" is Pagination even on a one-page document."""

from __future__ import annotations

from pdfa11y.adapters.enrich.rule_semantics import running_title
from pdfa11y.adapters.structure.rule_based import RuleBasedStructure, RuleStructureParams, _Analyzer
from pdfa11y.ir.models import BBox, DocumentIR, Line, PageIR, Role, SourceInfo, TextSpan

BODY = ("On a final note, the authors provide evidence that indirect reciprocity is unique to public goods and "
        "that the effect holds across several groups.")


def _ir(band_lines: list[tuple[str, float]], body_bottom: float = 57.5, band_size: float = 7.2) -> DocumentIR:
    """One page: ten body lines (11 pt) down to ``body_bottom`` and the given lines (text, y0) in the bottom band."""
    src = SourceInfo(filename="0103.pdf", sha256="0" * 64, size_bytes=1, pdf_version="1.7", page_count=1)
    ir = DocumentIR(ir_id="t", source=src)
    page = PageIR(index=0, width=612, height=792, mediabox=(0, 0, 612, 792))
    ir.pages.append(page)
    n = 0
    rows = [(BODY, body_bottom + 15.4 * i, 11.0) for i in range(10)] + [(t, y, band_size) for t, y in band_lines]
    for text, y0, size in rows:
        spans, x = [], 56.0
        for word in text.split():
            w = 0.5 * size * len(word)
            s = TextSpan(id=f"s{n}", page=0, op_index=n, char_start=0, char_end=len(word), text=word,
                         bbox=BBox(x0=x, y0=y0, x1=x + w, y1=y0 + size), font_size=size)
            page.spans.append(s)
            spans.append(s)
            x += w + 0.3 * size
            n += 1
        page.lines.append(Line(id=f"l{n}", page=0, span_ids=[s.id for s in spans], text=text, font_size=size,
                               bbox=BBox(x0=spans[0].bbox.x0, y0=y0, x1=spans[-1].bbox.x1, y1=y0 + size)))
    return ir


def _artifacts(ir: DocumentIR) -> list[str]:
    a = _Analyzer(ir, None, RuleStructureParams(detect_tables=False, offpage_artifacts=False), RuleBasedStructure())
    a.artifact_root = a.new_el(Role.DOCUMENT, None)
    a.detect_artifacts()
    ir.elements.update(a.elements)
    return [e.artifact.reason for e in a.elements.values() if e.role == Role.ARTIFACT and e.artifact]


def test_running_footer_on_a_single_page_is_pagination_and_gives_the_title():
    ir = _ir([("BEHAVIORAL ECONOMICS PRACTICUM 213", 31.3)])
    assert _artifacts(ir) == ["running title with page number in footer band"]
    assert running_title(ir) == "BEHAVIORAL ECONOMICS PRACTICUM"


def test_number_first_is_also_a_running_line():
    assert _artifacts(_ir([("18 Study on Plastics Use", 31.3)])) == ["running title with page number in footer band"]


def test_codes_years_sentences_and_dense_bands_are_not_running_lines():
    assert _artifacts(_ir([("0521 Environmental sciences", 31.3)])) == []                  # leading zero: a code
    assert _artifacts(_ir([("Annual figures for 2013", 31.3)])) == []                      # a year
    assert _artifacts(_ir([("as shown in the figure on page 12.", 31.3)])) == []          # ends a sentence
    rows = [("052 Environment", 40.0), ("0521 Environmental sciences", 30.0), ("10 Services", 20.0)]
    assert _artifacts(_ir(rows)) == []                                                       # table rows in the band


def test_needs_a_gap_to_the_body_and_a_small_font():
    assert _artifacts(_ir([("Results of the study 4", 46.0)], body_bottom=50.0)) == []   # touches the body text
    assert _artifacts(_ir([("Results of the study 4", 31.3)], band_size=14.0)) == []      # larger than body text


def test_running_head_with_unmapped_digit_reaching_below_the_band():
    """D63: "3\\ufffd4 Yarrow" (page number with a glyph mapped to U+FFFD) whose bottom lies 1.4 pt outside the band."""
    ir = _ir([], body_bottom=57.5)
    page = ir.pages[0]
    h = page.height
    y0 = h * (1 - 0.07) - 1.4                       # the line's centre is inside the top band, its bottom is not
    s = TextSpan(id="hs", page=0, op_index=999, char_start=0, char_end=10, text="3�4 Yarrow",
                 bbox=BBox(x0=60, y0=y0, x1=140, y1=y0 + 10), font_size=10.0)
    page.spans.append(s)
    page.lines.append(Line(id="lh", page=0, span_ids=["hs"], text=s.text, font_size=10.0, bbox=s.bbox))
    assert "running title with page number in header band" in _artifacts(ir)


def test_author_line_near_the_bottom_is_not_a_footer_by_its_centre():
    # no page number: the line must lie inside the band as before
    h = 792
    ir = _ir([], body_bottom=120)
    page = ir.pages[0]
    y0 = h * 0.07 - 5
    s = TextSpan(id="as", page=0, op_index=999, char_start=0, char_end=10, text="Text: ANDRÉ BEDNARZ",
                 bbox=BBox(x0=60, y0=y0, x1=200, y1=y0 + 9), font_size=9.0)
    page.spans.append(s)
    page.lines.append(Line(id="la", page=0, span_ids=["as"], text=s.text, font_size=9.0, bbox=s.bbox))
    assert _artifacts(ir) == []


def test_title_and_page_number_on_one_baseline_form_one_running_line():
    """D64: "Circulating Things, Circulating Stereotypes" and "73" are two lines of the header (01030000000008)."""
    ir = _ir([], body_bottom=120)
    page = ir.pages[0]
    for k, (text, x0) in enumerate((("Circulating Things, Circulating Stereotypes", 57.0), ("73", 482.0))):
        s = TextSpan(id=f"h{k}", page=0, op_index=900 + k, char_start=0, char_end=len(text), text=text,
                     bbox=BBox(x0=x0, y0=760, x1=x0 + 5 * len(text), y1=770), font_size=10.0)
        page.spans.append(s)
        page.lines.append(Line(id=f"lh{k}", page=0, span_ids=[s.id], text=text, font_size=10.0, bbox=s.bbox))
    reasons = _artifacts(ir)
    assert "running title with page number in header band" in reasons and "page-number pattern in header band" in reasons
    assert running_title(ir) == "Circulating Things, Circulating Stereotypes"


def test_author_running_head_is_not_a_title():
    from pdfa11y.adapters.enrich.rule_semantics import AUTHOR_HEAD
    assert AUTHOR_HEAD.fullmatch("Al-Ogayyel and Oskay") and AUTHOR_HEAD.fullmatch("Smith et al.")
    assert not AUTHOR_HEAD.fullmatch("Study on Plastics Use and Waste Management")
