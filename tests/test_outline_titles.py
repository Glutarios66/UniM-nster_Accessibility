"""D39: bookmark titles rebuilt from the heading's spans (cases taken from wissen_leben, lehrreich, Erstsemester and
the Abschlussbericht among the Test Files)."""

from __future__ import annotations

from itertools import count

from pdfa11y.adapters.writer.outline_titles import bookmark_title
from pdfa11y.ir.models import BBox, TextSpan

_ids = count()


def sp(text, op, x0, x1, y0, size=10.0, space_after=True, cs=0):
    return TextSpan(id=f"s{next(_ids)}", page=0, op_index=op, char_start=cs, char_end=cs + len(text), text=text,
                    bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y0 + size), font_size=size, space_after=space_after)


def title(spans):
    return bookmark_title(spans, " ".join(s.text for s in spans))


def test_tilted_two_line_title_uses_stream_order():
    # lehrreich p. 5: "Neue Antworten / auf alte Fragen", rising baselines; sorted by x the lines interleave
    s = [sp("Neue", 488, 649.8, 718.1, 205.2, 36, cs=0), sp("auf", 496, 649.8, 692.2, 170.5, 36, cs=0),
         sp("alte", 496, 699.2, 750.3, 181.0, 36, cs=4), sp("Antworten", 488, 725.1, 866.1, 221.3, 36, False, cs=5),
         sp("Fragen", 496, 757.3, 848.5, 193.3, 36, cs=9)]
    assert title(s) == "Neue Antworten auf alte Fragen"


def test_overprinted_letter_spaced_text():
    # wissen p. 1: the same letter-spaced text printed twice on the same spot
    first = [sp("FACH", 816, 101.5, 132.7, 170.7), sp("BE", 816, 134.5, 148.4, 170.7), sp("R", 816, 150.2, 156.9, 170.7),
             sp("E", 816, 159.1, 165.0, 170.7), sp("ICH", 816, 166.8, 188.7, 170.7), sp("16", 816, 194.2, 205.6, 170.7)]
    x = 211.1
    for c in ["F", "E", "I", "E", "R", "L", "ICH"]:  # "FEIERLICH", 2 pt tracking
        w = 5.5 * len(c)
        first.append(sp(c, 816, x, x + w, 170.7)); x += w + 2.0
    dup = [sp(s.text, 823, s.bbox.x0, s.bbox.x1, s.bbox.y0) for s in first]
    mixed = [x for pair in zip(first, dup) for x in pair]
    assert title(mixed) == "FACHBEREICH 16 FEIERLICH"


def test_letter_spaced_capitals_and_word_gaps():
    letters = "ZEITEN"
    s = [sp(c, 5, 10 + 14 * i, 20 + 14 * i, 100, 20) for i, c in enumerate(letters)]
    s.append(sp("&", 5, 10 + 14 * 6 + 12, 20 + 14 * 6 + 12, 100, 20))
    assert title(s).startswith("ZEITEN &")


def test_numbers_and_separators_are_not_letter_spacing():
    s = [sp("4", 2172, 949.6, 957.2, 622.9, 13.5, False), sp("Institute", 2180, 960.3, 1009.9, 622.9, 13.5),
         sp("|", 2180, 1016.0, 1019.7, 622.9, 13.5), sp("51", 2188, 1025.8, 1037.9, 622.9, 13.5),
         sp("Professuren", 2196, 1040.9, 1111.5, 622.9, 13.5, False)]
    assert title(s) == "4 Institute | 51 Professuren"


def test_drop_cap_and_hyphenation():
    # wissen p. 6: drop cap "W" + "as ist die älteste erhaltene Über-" / "setzung?"
    s = [sp("W", 745, 50.8, 73.3, 381.4, 27.34, False), sp("as", 749, 74.7, 84.7, 398.6, cs=0),
         sp("setzung?", 754, 74.7, 114.3, 386.6, space_after=False), sp("ist", 749, 87.1, 98.2, 398.6, cs=3),
         sp("die", 749, 100.5, 114.1, 398.6, cs=7), sp("Über", 749, 192.5, 213.3, 398.6, space_after=False, cs=29),
         sp("-", 752, 213.3, 216.6, 398.6, space_after=False)]
    assert title(s) == "Was ist die Übersetzung?"


def test_smaller_text_in_a_heading_is_dropped():
    # lehrreich p. 4: 36 pt title with a 14 pt subtitle line grouped into it
    s = [sp("Kritisches", 653, 130.4, 266.2, 307.5, 35.9, cs=0), sp("Denken", 653, 273.2, 374.4, 337.9, 36.3, cs=11),
         sp("Die", 670, 382.1, 402.6, 283.5, 14), sp("Arbeit", 670, 406.3, 441.8, 283.5, 14, cs=4)]
    assert title(s) == "Kritisches Denken"


def test_closing_quote_keeps_the_space():
    s = [sp("„Springende", 1, 10, 80, 100), sp("Gene“", 1, 84, 120, 100, cs=12), sp("als", 1, 124, 140, 100, cs=18)]
    assert title(s) == "„Springende Gene“ als"


def test_text_on_a_curve_is_one_word():
    # Erstsemester p. 6: "Volluniversität" set letter by letter along a curve
    word = "Volluniversität"
    s = [sp(c, 4380 + 6 * i, 454.3 + 4.0 * i, 462.0 + 4.0 * i, 304.4 - 0.5 * i, 9.5, False) for i, c in enumerate(word)]
    assert title(s) == word


def test_plain_heading_unchanged():
    s = [sp("2.3", 1, 10, 25, 100, 12), sp("Tabelle", 1, 30, 70, 100, 12, cs=4), sp("mit", 1, 74, 90, 100, 12, cs=12)]
    assert title(s) == "2.3 Tabelle mit"
