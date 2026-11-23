"""D52: ActualText with word spaces for text blocks whose word gaps exist only as positioning."""

from __future__ import annotations

from pdfa11y.adapters.enrich.word_spaces import WordSpaces, missing_space_gaps, unsuitable
from pdfa11y.ir.models import BBox, ContentRef, Element, Role, TextSpan


def _span(i, text, x0, x1, y0=100, y1=110, space_after=False, page=0):
    return TextSpan(id=f"s{i}", page=page, op_index=i, char_start=0, char_end=len(text), text=text,
                    bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y1), font_size=10, space_after=space_after)


def _ir(spans, role=Role.P, **kw):
    return spans, Element(id="e1", role=role, pages=[0], content=[ContentRef(kind="span", ref_id=s.id, page=0) for s in spans],
                          **kw)


def _run(spans, el, extra=None):
    class FakeIR:
        def __init__(self):
            self.elements = {el.id: el, **(extra or {})}
            self.decisions = []

        def span_index(self):
            return {s.id: s for s in spans}

        def add_decision(self, **kw):
            self.decisions.append(kw)
    ir = FakeIR()
    a = WordSpaces()
    return a.run(ir, None, a.parse_params({})), ir


def test_glued_words_get_actual_text_with_spaces():
    spans = [_span(0, "With", 0, 20), _span(1, "this", 23, 40), _span(2, "setup", 43, 70)]
    _, el = _ir(spans)
    res, ir = _run(spans, el)
    assert el.actual_text == "With this setup" and res.counts["gaps_repaired"] == 2
    assert ir.decisions and ir.decisions[0]["rule"] == "word_spaces.actual_text"


def test_real_spaces_children_and_existing_text_are_left_alone():
    spaced = [_span(0, "With", 0, 20, space_after=True), _span(1, "this", 23, 40)]
    _, el = _ir(spaced)
    _run(spaced, el)
    assert el.actual_text is None                                   # a real space is in the content
    glued = [_span(0, "With", 0, 20), _span(1, "this", 23, 40)]
    _, el = _ir(glued, alt=None)
    el.children = ["e2"]                                            # e.g. a Link or Formula inside the paragraph
    res, ir = _run(glued, el)
    # D69: the paragraph keeps no ActualText of its own; its run of glyphs gets a Span with the ActualText
    assert el.actual_text is None and res.counts["segment_spans"] == 1
    span = ir.elements[[c for c in el.children if c != "e2"][0]]
    assert span.role == Role.SPAN and span.actual_text == "With this" and not el.content
    _, el = _ir(glued, actual_text="author text")
    _run(glued, el)
    assert el.actual_text == "author text"                          # never overwritten


def test_line_changes_are_not_gaps_and_unclear_blocks_get_no_actual_text():
    """2026-11-20 review of GPT.pdf p. 10: a rotated margin label ("L", "A" stacked at x 787) drawn into a heading and
    table cells read as one paragraph produced wrong ActualText. Such blocks get none."""
    two_lines = [_span(0, "end", 0, 20, y0=120, y1=130), _span(1, "next", 0, 20)]
    assert missing_space_gaps(two_lines) == 0                       # readers treat a line change as a break
    heading = [_span(0, "written", 0, 50), _span(1, "alternative", 53, 130),
               _span(2, "L", 787, 797, y0=103, y1=110), _span(3, "A", 787, 797, y0=96, y1=103)]
    assert unsuitable(heading) in ("wide_gap", "vertical")
    assert unsuitable(heading[:3]) == "wide_gap"                    # "alternative" -> "L": 657 pt on one line
    _, el = _ir(heading)
    res, _ = _run(heading, el)
    assert el.actual_text is None and res.counts["skipped_vertical"] + res.counts["skipped_wide_gap"] == 1
    assert unsuitable([_span(0, "T", 787, 797, y0=110, y1=117), _span(1, "R", 787, 797, y0=102, y1=110)]) == "vertical"
    cells = [_span(0, "OCR", 59, 78), _span(1, "coverage", 81, 121), _span(2, "42%", 194, 213)]   # 8 em to the cell
    assert unsuitable(cells) == "wide_gap"
    reordered = [_span(0, "a", 0, 6), _span(1, "b", 20, 26), _span(2, "+", 10, 16)]           # "+" drawn last
    assert unsuitable(reordered) == "order"


def test_letter_spaced_runs_stay_one_word():
    from pdfa11y.adapters.enrich.word_spaces import spaced_text
    sp = [_span(i, ch, 10 * i, 10 * i + 5) for i, ch in enumerate("SPERR")]      # S P E R R, 5 pt apart
    word = [_span(9, "Satz", 60, 80)]
    assert missing_space_gaps(sp) == 0 and missing_space_gaps(sp + word) == 1   # only the gap before "Satz"
    assert spaced_text(sp + word) == "SPERR Satz"
    short = [_span(0, "1", 0, 5), _span(1, "or", 8, 18), _span(2, "p", 21, 26)]    # not letter spacing
    assert spaced_text(short) == "1 or p"


def _tj_pdf(path, content: bytes):
    import pikepdf
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    page = pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 400, 200],
                              Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                              Contents=pdf.make_stream(content))
    pdf.pages.append(pikepdf.Page(page))
    pdf.save(path)
    return path


def test_layout_records_real_space_characters(tmp_path):
    """D52: space_after is also true for a gap that splits one operator's glyphs; space_char_after/_before are true
    only for a whitespace character."""
    from pdfa11y.infrastructure.settings import get_settings
    from pdfa11y.pipeline.context import StageContext
    from pdfa11y.pipeline.registry import get_adapter

    def spans(content):
        pdf = _tj_pdf(tmp_path / f"t{abs(hash(content))}.pdf", content)
        ctx = StageContext(run_id="t", work_dir=tmp_path, source_pdf=pdf, settings=get_settings())
        ir = None
        for n in ("pikepdf_parser", "pdfminer_grounded"):
            a = get_adapter(n)
            ir = a.run(ir, ctx, a.parse_params({})).ir
        return ir.pages[0].spans
    kern = spans(b"BT /F1 12 Tf 20 100 Td [(With) -300 (this) -300 (setup)] TJ ET")
    assert [s.text for s in kern] == ["With", "this", "setup"]
    assert kern[0].space_after and kern[0].space_char_after is False            # gap only
    real = spans(b"BT /F1 12 Tf 20 100 Td (With this setup) Tj ET")
    assert [s.text for s in real] == ["With", "this", "setup"] and real[0].space_char_after is True
    lead = spans(b"BT /F1 12 Tf 20 100 Td (With) Tj ( this) Tj ET")
    assert lead[-1].text == "this" and lead[-1].space_char_before is True
    assert missing_space_gaps(kern) == 2 and missing_space_gaps(real) == 0 and missing_space_gaps(lead) == 0


def test_icons_overprint_and_nested_lists_get_no_actual_text():
    """2026-11-21 check with pdfeval UND-03-D3: an icon from the private use area (Erstsemester), text drawn twice for
    an outline effect (wissen_leben "FACHFACH BEBE") and an LBody whose item holds a nested list (db2518: the writer
    moves the list into the LBody, so an ActualText would hide it) must not get an ActualText."""
    from pdfa11y.ir.models import Element
    icon = [_span(0, "", 0, 8), _span(1, "An", 12, 22), _span(2, "der", 25, 40)]
    _, el = _ir(icon)
    res, _ = _run(icon, el)
    assert el.actual_text is None and res.counts["skipped_pua"] == 1
    twice = [_span(0, "FACH", 0, 30), _span(1, "FACH", 0.3, 30.3), _span(2, "BEREICH", 40, 90)]
    _, el = _ir(twice)
    res, _ = _run(twice, el)
    assert el.actual_text is None and res.counts["skipped_overprint"] == 1
    words = [_span(0, "Förderbedingungen", 0, 80), _span(1, "sind:", 84, 100)]
    _, body = _ir(words, role=Role.LBODY)
    body.parent_id = "li"
    li = Element(id="li", role=Role.LI, children=["lbl", body.id, "sub"])
    extra = {"li": li, "lbl": Element(id="lbl", role=Role.LBL), "sub": Element(id="sub", role=Role.L)}
    res, _ = _run(words, body, extra)
    assert body.actual_text is None and res.counts["skipped_nested"] == 1


def test_unmapped_glyphs_and_reading_order_against_the_stream_get_no_actual_text():
    """2026-11-21 (wissen_leben, info_plagiate): "(cid:41)" placeholders and a reading sequence that differs from the
    content stream (the writer keeps stream order inside a marked-content sequence) give no ActualText."""
    from pdfa11y.adapters.enrich.word_spaces import _stream_order
    cid = [_span(0, "(cid:41)", 0, 8), _span(1, "Frauenstr.", 12, 50)]
    _, el = _ir(cid)
    res, _ = _run(cid, el)
    assert el.actual_text is None and res.counts["skipped_unmapped"] == 1
    a, b = _span(5, "Praxis.", 0, 30), _span(2, "Die", 34, 50)          # read first, drawn later
    assert not _stream_order([a, b]) and _stream_order([b, a])


def test_runs_between_children_get_their_own_span():
    """D69: "With this [Link] and that": two runs around the child, each with its own Span and ActualText, and the
    children ordered by their first glyph (the writer keeps the reading order)."""
    spans = [_span(0, "With", 0, 20), _span(1, "this", 23, 40), _span(2, "link", 43, 60), _span(3, "and", 63, 80),
             _span(4, "that", 83, 100)]
    refs = [ContentRef(kind="span", ref_id=s.id, page=0, seq=i) for i, s in enumerate(spans)]
    el = Element(id="e1", role=Role.P, pages=[0], content=[r for r in refs if r.ref_id != "s2"], children=["e2"])
    link = Element(id="e2", role=Role.LINK, pages=[0], parent_id="e1", content=[refs[2]])
    res, ir = _run(spans, el, extra={"e2": link})
    assert res.counts["segment_spans"] == 2
    texts = [ir.elements[c].actual_text for c in el.children]
    assert texts == ["With this", None, "and that"]


def test_block_against_the_stream_is_split_into_runs():
    """D75 (01030000000029.pdf): a math symbol drawn before the words around it no longer leaves the whole paragraph
    without spaces; each run in stream order gets its own Span, the symbol stays outside."""
    words = [_span(1, "every", 0, 25), _span(2, "state", 28, 50), _span(0, "≈", 53, 60),   # symbol drawn first
             _span(3, "with", 63, 80), _span(4, "lower", 83, 105)]
    refs = [ContentRef(kind="span", ref_id=s.id, page=0, seq=i) for i, s in enumerate(words)]
    el = Element(id="e1", role=Role.P, pages=[0], content=list(refs))
    res, ir = _run(words, el)
    assert res.counts["order_split_blocks"] == 1 and el.actual_text is None
    texts = [ir.elements[c].actual_text for c in el.children]
    assert texts == ["every state", "with lower"]
    assert [r.ref_id for r in el.content] == ["s0"]  # the symbol stays in the paragraph, between the two Spans
