"""D68: justified lines are not cut into columns, indented first lines start paragraphs, list and heading fixes."""

from __future__ import annotations

from pdfa11y.adapters.layout.xycut import Box, _justified_cut, xycut
from pdfa11y.adapters.structure.rule_based import (
    ADDRESS_ONLY_RE, CAPTION_RE, CAPTION_SENTENCE_RE, _marker_key,
)
from pdfa11y.ir.models import BBox, Line


def _row(words: list[tuple[float, float]], y: float, size: float = 11.0) -> list[Box]:
    return [Box(x0, y, x1, y + size, size, f"w{x0}") for x0, x1 in words]


def test_justified_line_is_not_cut_but_a_gutter_is():
    # gesamt_mit_db2522 p. 13: "(3) Die Gleichstellungsbeauftragte nimmt beratend an den Sitzungen der" (15 pt spaces)
    line1 = _row([(89, 102), (107, 123), (138, 266), (282, 312), (327, 370), (385, 397), (413, 431), (446, 494),
                  (509, 525)], 361)
    line2 = _row([(107, 210), (214, 266)], 345)
    boxes = line1 + line2
    assert _justified_cut(boxes, (266, 282), 11.0)
    leaves = xycut(boxes)
    assert len(leaves) == 2 and {round(b.x0) for b in leaves[0]} == {round(b.x0) for b in line1}
    # wissen_leben p. 7: three columns, stretched word gaps 9.2-9.6 pt, gutters 15.6 pt
    row = _row([(594, 659), (668, 733), (743, 760), (776, 842), (851, 866), (876, 920), (929, 941)], 170, 10.0)
    assert not _justified_cut(row, (760, 776), 10.0)
    # a row that also spans a wide gutter is never a justified line
    row = _row([(10, 40), (43, 80), (83, 120), (200, 230), (233, 260), (275, 300)], 100, 10.0)
    assert not _justified_cut(row, (260, 275), 10.0)


def _line(x0: float, x1: float, y0: float, text: str, size: float = 10.0) -> Line:
    return Line(id=f"l{x0}{y0}", page=0, span_ids=[], text=text, font_size=size,
                bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y0 + size))


def test_first_line_indent_starts_a_paragraph():
    cur = [_line(281, 490, 664, "defetishize them and expose the power structures"),
           _line(281, 420, 651, "in which they are involved.")]
    ln = _line(293, 490, 638, "Thus, as Makdisi and Nussbaum sum up in their")
    nxt = _line(281, 490, 625, "introduction to The Arabian Nights in Historical")
    assert _indent(cur, ln, nxt)
    # hanging indent (footnote, bibliography): the next line stays indented
    assert not _indent([_line(57, 266, 100, "86 Elaine Freedgood, Introduction."), _line(57, 266, 88, "x.")],
                       _line(70, 266, 76, "The Idea in Things"), _line(70, 266, 64, "Novel (Chicago"))
    # a line that does not follow a sentence end and reaches the right edge continues the paragraph
    assert not _indent(cur[:1] + [_line(281, 490, 651, "in which they are involved and")], ln, nxt)


def _indent(cur, ln, nxt) -> bool:
    from pdfa11y.adapters.structure.rule_based import _Analyzer
    return _Analyzer._first_line_indent(cur, ln, nxt)


def test_marker_shape_and_address_and_caption_sentences():
    assert _marker_key("12.") == _marker_key("1.") == "#."
    assert _marker_key("a)") == _marker_key("(iv)")[1:] == "a)"
    assert _marker_key("•") != _marker_key("–")
    assert ADDRESS_ONLY_RE.match("info@wiwi.uni-muenster.de") and ADDRESS_ONLY_RE.match("uni.ms/igjal")
    assert not ADDRESS_ONLY_RE.match("2.1 Methods")
    for text, caption in (("Figure 8.16 indicates the complex nature", False), ("Figure 4.2 William Hogarth", True),
                          ("Abbildung 3 zeigt", False), ("Abbildung 3: zeigt die", True), ("Table 1 Results", True)):
        assert (bool(CAPTION_RE.match(text)) and not CAPTION_SENTENCE_RE.match(text)) is caption, text


def test_heading_guard_holds_for_every_proposal():
    """D77: key figures, icons and bare addresses never become headings, also when a language model proposes it
    (lehrreich p. 48: “816 Studierende”, “i” as H3/H2)."""
    from pdfa11y.adapters.structure.rule_based import heading_veto
    assert heading_veto("816 Studierende", {"key_figure"})
    assert heading_veto("i", set()) and heading_veto("•", set())
    assert heading_veto("info.mhs@uni-muenster.de", set())
    assert heading_veto("6 Institute", set()) is None          # a real (short) heading stays possible
    assert heading_veto("2.1 Methods", set()) is None
