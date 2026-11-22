"""ADR-0021: artifact text outside the visible page area is no content; ADR-0022: OPE-07-S1 sees the paragraph."""

from __future__ import annotations

import pikepdf

from conftest import rule

HIDDEN = "Text of the neighbouring page that the excerpt keeps outside its crop box but never shows"


def _with_offpage_text(src, dst, artifact: bool):
    with pikepdf.open(src) as pdf:
        page = pdf.pages[0]
        font = next(iter(page.Resources.Font.keys()))
        w = float(page.mediabox[2])
        tag = b"/Artifact BMC" if artifact else b"/Span BMC"
        extra = (b"\n" + tag + b" BT " + font.encode() + b" 10 Tf " + str(w + 90).encode() + b" 400 Td (" +
                 HIDDEN.encode() + b") Tj ET EMC\n")
        page.contents_add(pdf.make_stream(extra), prepend=False)
        pdf.save(dst)
    return dst


def test_offpage_artifact_text_is_no_content_but_untagged_offpage_text_is(docs, tmp_path):
    from pdfeval.facts import extract
    from pdfeval.runner import evaluate
    base = extract(docs["good"])
    art = _with_offpage_text(docs["good"], tmp_path / "art.pdf", True)
    f = extract(art)
    assert f.pages[0].offpage_artifact_glyphs == len(HIDDEN)
    assert len(f.pages[0].glyphs) == len(base.pages[0].glyphs)
    assert not any("neighbouring" in l.text for l in f.pages[0].lines)
    r = rule(evaluate(art, use_verapdf=False), "PER-03-D2")
    assert not any("Fließtext im mittleren Seitenbereich" in x.message for x in r.findings)
    # text outside the page that is *not* an artifact is still read by assistive technology: it stays content
    span = extract(_with_offpage_text(docs["good"], tmp_path / "span.pdf", False))
    assert span.pages[0].offpage_artifact_glyphs == 0
    assert any("neighbouring" in l.text for l in span.pages[0].lines)


def test_link_purpose_input_holds_the_surrounding_paragraph(docs):
    from test_semantic import _ctx_for
    from pdfeval.semantic.inputs import BUILDERS
    items = BUILDERS["link_purpose"](_ctx_for(docs["good"]), {})
    assert items, "fixture has links"
    assert all("Umgebender Absatz (programmatischer Kontext):" in it.data for it in items)


def test_empty_scanned_page_needs_no_text_layer(tmp_path):
    """PER-19-D2 1.1.0: a full-page image that is (nearly) white is an empty scanned page, not a missing text layer."""
    import numpy as np
    from PIL import Image
    from reportlab.pdfgen import canvas
    from conftest import rule
    from pdfeval.runner import evaluate
    img = np.full((800, 600, 3), 255, np.uint8)
    img[5:8, 5:9] = 90  # a few specks, as on a scanned back side
    Image.fromarray(img).save(tmp_path / "blank.png")
    c = canvas.Canvas(str(tmp_path / "blank.pdf"), pagesize=(600, 800))
    c.drawImage(str(tmp_path / "blank.png"), 0, 0, 600, 800)
    c.save()
    r = rule(evaluate(tmp_path / "blank.pdf", use_verapdf=False), "PER-19-D2")
    assert r.status == "not_applicable" and "leere Seite" in r.findings[0].message
