"""Glyphless OCR text layer (adapters/ocr/text_layer.py) and the EasyOCR/PaddleOCR adapters - no OCR tool needed."""

from __future__ import annotations

import os
from pathlib import Path

import pikepdf
import pytest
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
    for name, stage in (("easyocr", "text_recovery"), ("paddleocr", "text_recovery"), ("rapidocr", "text_recovery"),
                        ("paddle_layout", "structure")):
        assert get_adapter(name).stage.value == stage
    rep = capabilities_report()
    assert "easyocr" in rep and "paddleocr" in rep and "rapidocr" in rep


def test_rapidocr_command_language_and_pins(monkeypatch, tmp_path):
    """The adapter calls rapidocr_runner.py in its pinned isolated env with the language code and model size."""
    from types import SimpleNamespace
    from pdfa11y.adapters.ocr import external_ocr
    from pdfa11y.pipeline.registry import get_adapter
    calls = []
    monkeypatch.setattr(external_ocr, "_run_isolated", lambda env, cmd, script, args, timeout, **kw: calls.append(
        (env, cmd, script, args)) or {"pages": {}})
    monkeypatch.setenv("PDFA11Y_MODEL_DIR", str(tmp_path))
    ad = get_adapter("rapidocr")
    ctx = SimpleNamespace(working_pdf=tmp_path / "in.pdf", settings=SimpleNamespace(cache_dir=tmp_path / "cache"))
    for lang, size, expected in (("deu+eng", "tiny", "de"), ("eng", "medium", "en")):
        ad._recognise(ctx, [0, 2], ad.Params(lang=lang, model_size=size))
        env, cmd, script, args = calls[-1]
        assert env == "PDFA11Y_RAPIDOCR_CMD" and script == "rapidocr_runner.py"
        assert "rapidocr==3.10.0" in cmd and "onnxruntime==1.31.0" in cmd
        assert args[1:4] == ["0,2", "300", expected] and args[4].endswith("rapidocr") and args[5] == size
    import pytest
    with pytest.raises(Exception):
        ad.Params(model_size="huge")


def test_ocr_engine_setting_reorders_only_default_chains():
    """PDFA11Y_OCR_ENGINE puts one engine first in the default OCR chains; comparison pipelines stay unchanged."""
    import pytest
    import yaml
    from pdfa11y.pipeline.config import PipelineConfig, apply_ocr_engine, list_pipeline_files

    def load_pipeline(name):  # the YAML as written, independent of a local .env
        return PipelineConfig.model_validate(yaml.safe_load(list_pipeline_files()[name].read_text(encoding="utf-8")))
    base = load_pipeline("baseline")
    st = next(s for s in base.steps if s.stage.value == "text_recovery")
    assert st.adapter == "rapidocr" and st.fallback == ["paddleocr", "tesseract_ocr", "none"]
    assert st.params["model_size"] == "tiny"  # 2026-11-21 author: tiny
    for name in ("baseline", "hybrid", "auto"):
        cfg = apply_ocr_engine(load_pipeline(name).model_copy(deep=True), "paddleocr")
        st = next(s for s in cfg.steps if s.stage.value == "text_recovery")
        assert st.adapter == "paddleocr" and st.fallback == ["rapidocr", "tesseract_ocr", "none"]
        assert "model_size" not in st.params and st.params["lang"] == "deu+eng"
    single = apply_ocr_engine(load_pipeline("rapidocr").model_copy(deep=True), "paddleocr")
    assert next(s for s in single.steps if s.stage.value == "text_recovery").adapter == "rapidocr"
    assert apply_ocr_engine(load_pipeline("baseline"), "paddleocr").config_hash() != base.config_hash()
    with pytest.raises(ValueError):
        apply_ocr_engine(load_pipeline("baseline"), "foo")


# --- Regression: RapidOCR on GPT.pdf p. 13 (2026-11-18) ----------------------------------------------------------------
# With RapidOCR's default box expansion (unclip 1.6) the line "Notes: äöü ß éñ 123,456.78" lost a space (PER-19), and the
# slightly different line boxes let the rules and llm_refine tag the scanned table's cells as H3/H4, so genai_tables
# rejected the table ("text belongs to ['H3', 'H4']": PER-13, PER-08). Fixed by unclip 1.5 as in PaddleOCR; PP-OCRv5
# mobile detection had split lines (E8, technology-benchmark.md section 15, D47).

def test_rapidocr_runner_settings_match_paddleocr():
    """The runner is not importable without its isolated environment, so its settings are checked in the source."""
    import re
    from pdfa11y.adapters.external import __file__ as ext
    src = (Path(ext).parent / "rapidocr_runner.py").read_text(encoding="utf-8")
    assert re.search(r'"Det\.unclip_ratio":\s*1\.5\b', src)          # PER-19 space on GPT.pdf p. 13
    assert re.search(r'"Global\.use_cls":\s*False', src)             # no text-line classifier, as paddle_runner
    m = re.search(r'"Global\.max_side_len":\s*(\d+)', src)
    assert m and int(m.group(1)) >= 4000                              # no downscaling of a 300-dpi A4 page
    assert "OCRVersion.PPOCRV6" in src and "PPOCRV5" not in src       # PP-OCRv5 mobile split lines


@pytest.mark.skipif(os.environ.get("PDFA11Y_TEST_REAL_OCR") != "1",
                    reason="real RapidOCR (isolated env, models); set PDFA11Y_TEST_REAL_OCR=1")
def test_rapidocr_gpt_page13_lines(tmp_path, monkeypatch):
    """Real RapidOCR on the scanned page of GPT.pdf: whole lines, the table cells as separate lines, spaces kept."""
    from types import SimpleNamespace
    from pdfa11y.adapters.ocr.external_ocr import RapidOCRText
    monkeypatch.delenv("PDFA11Y_RAPIDOCR_CMD", raising=False)
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("PDFA11Y_MODEL_DIR", str(root / "var" / "models"))
    ad = RapidOCRText()
    ctx = SimpleNamespace(working_pdf=root / "Test Files" / "GPT.pdf", settings=SimpleNamespace(cache_dir=tmp_path))
    words = ad._recognise(ctx, [12], ad.Params())["pages"]["12"]["words"]
    lines = [w["text"] for w in words]
    assert len(lines) == 23
    assert "Notes: äöü ß éñ 123,456.78" in lines                          # PER-19
    for cell in ("ID", "Variable", "Result", "R1", "Language", "German", "Figure", "Diagram", "Formula", "x squared"):
        assert cell in lines                                              # one line per table cell (PER-13 input)
