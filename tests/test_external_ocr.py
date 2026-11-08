"""Glyphless OCR text layer (adapters/ocr/text_layer.py) and the EasyOCR/PaddleOCR adapters - no OCR tool needed."""

from __future__ import annotations

import pikepdf
import pdfplumber

from pdfa11y.adapters.ocr.text_layer import Word, add_text_layer, glyphless_font


def test_text_layer_is_invisible_unicode_and_in_place(tmp_path):
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(595, 842))
    words = [Word("Prüfungsausschuss", 72, 700, 272, 712), Word("§ 3 Förderung – ß", 72, 650, 222, 662)]
    assert add_text_layer(pdf, 0, words, glyphless_font(pdf)) == 2
    out = tmp_path / "ocr.pdf"
    pdf.save(out)
    with pdfplumber.open(out) as d:
        page = d.pages[0]
        assert "Prüfungsausschuss" in page.extract_text() and "§ 3 Förderung – ß" in page.extract_text()
        chars = [c for c in page.chars if c["text"] == "P"]
        assert abs(chars[0]["x0"] - 72) < 0.5 and abs(page.height - chars[0]["bottom"] - 700) < 1.0
        last = [c for c in page.chars if c["text"] == "s"][-1]
        assert abs(last["x1"] - 272) < 0.5  # Tz stretches the word to its box
        assert sum(c["text"] == " " for c in page.chars) == 4 + 2  # inner spaces + one real space after each word
    with pikepdf.open(out) as p:
        font = p.pages[0].Resources.Font["/OCRGlyphless"]
        assert font.Subtype == "/Type0" and "/FontFile2" in font.DescendantFonts[0].FontDescriptor
        ops = [str(o.operator) for o in pikepdf.parse_content_stream(p.pages[0])]
        assert ops.count("Tr") == 2 and ops[0] == "q"


def test_easyocr_and_paddle_adapters_registered():
    from pdfa11y.infrastructure.capabilities import capabilities_report
    from pdfa11y.pipeline.registry import get_adapter
    for name, stage in (("easyocr", "text_recovery"), ("paddleocr", "text_recovery"), ("paddle_layout", "structure")):
        assert get_adapter(name).stage.value == stage
    rep = capabilities_report()
    assert "easyocr" in rep and "paddleocr" in rep
