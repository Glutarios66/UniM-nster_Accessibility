"""D75: Unicode of TeX math fonts from glyph shapes (Latin Modern Math as reference)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pdfa11y.adapters.parsing import math_glyphs as mg


def _ref_contours(ch: str):
    from fontTools.ttLib import TTFont
    font = TTFont(str(mg.REF_FONT))
    gs = font.getGlyphSet()
    pen = mg._FlatPen(1000.0 / font["head"].unitsPerEm)
    gs[font.getBestCmap()[ord(ch)]].draw(pen)
    return pen.contours


def test_shapes_are_identified_and_decisions_are_conservative():
    ranked = mg.identify(_ref_contours("="))
    assert ranked[0][1] == "=" and ranked[0][0] > 0.99
    assert mg.decide(ranked, "¼") == ("=", ranked[0][0])        # Latin-1 fraction for a math glyph: replaced
    assert mg.decide(ranked, "�")[0] == "="                 # replacement character: replaced
    assert mg.decide(ranked, "=") is None                        # already right
    dot = mg.identify(_ref_contours("."))
    assert mg.decide(dot, ":")[0] == "."                         # “:” does not fit a glyph that draws “.”
    assert mg.decide(dot, "·") is None                           # a valid character outside the references stays
    assert mg.decide([(0.8, "a"), (0.75, "b")], "") is None      # ambiguous: no margin


def test_tex_excerpt_gets_correct_symbols():
    pdf_path = Path(__file__).resolve().parents[1] / "opendataloader_pdfs" / "01030000000029.pdf"
    if not pdf_path.exists():
        pytest.skip("test document not available")
    import pikepdf
    with pikepdf.open(pdf_path) as pdf:
        recs = mg.repair(pdf)
    got = {(r["glyph"], r["new"]) for r in recs}
    assert {("onequarter", "="), ("thorn", "+"), ("C0", "−"), ("C138", "]"), ("C6", "±"), ("colon", ".")} <= got
