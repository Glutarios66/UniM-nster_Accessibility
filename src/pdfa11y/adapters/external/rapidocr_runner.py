"""RapidOCR (Apache-2.0, ONNX Runtime) text-line recognition -> words JSON (isolated environment).

usage: python rapidocr_runner.py IN.pdf OUT.json PAGES DPI LANG MODEL_DIR SIZE
PAGES: comma-separated 0-based page indices; LANG: language code of the multilingual PP-OCRv6 models ("de", "en", ...);
SIZE: PP-OCRv6 model size tiny | small | medium (medium = the models PaddleOCR 3.7.0 loads for German).
Output: as easyocr_runner.py; one entry per recognised text line, like paddle_runner.py.

Settings: no text-line orientation classifier (as paddle_runner.py) and no downscaling of the rendered page (RapidOCR's
default limit of 2000 px lost accuracy and umlauts, E8). PP-OCRv6 detection keeps whole lines; the PP-OCRv5
mobile detector split them (60 instead of 23 boxes on GPT.pdf p. 13) and worsened headings and lists downstream
(technology-benchmark.md section 15). Models are downloaded on first use into MODEL_DIR; RapidOCR checks each model file
against the SHA-256 pinned in its release.
"""

import json
import sys
from enum import Enum
from importlib.metadata import version

import numpy as np
import pypdfium2 as pdfium
from rapidocr import ModelType, OCRVersion, RapidOCR


def main(src, out, pages, dpi, lang, model_dir, size="medium"):
    # RapidOCR 3.10 routes the multilingual PP-OCRv6 models by language code, but its parameter check only accepts
    # Enum members and its LangDet/LangRec enums have no "de"; an Enum with the same value passes both.
    code = Enum("Lang", {"CODE": lang}).CODE
    mt = ModelType(size)
    engine = RapidOCR(params={
        "Global.model_root_dir": model_dir, "Global.log_level": "warning",
        # no downscaling, no text-line classifier; box expansion 1.5 as in PaddleOCR's OCR pipeline (RapidOCR: 1.6, which
        # merged "ß éñ" into "ßéñ" on GPT.pdf p. 13); otherwise RapidOCR's own detection thresholds (copying all of
        # PaddleOCR's did not bring the structure closer, E8, technology-benchmark.md section 15)
        "Global.max_side_len": 10000, "Global.use_cls": False, "Det.unclip_ratio": 1.5,
        "Det.ocr_version": OCRVersion.PPOCRV6, "Det.model_type": mt, "Det.lang_type": code,
        "Rec.ocr_version": OCRVersion.PPOCRV6, "Rec.model_type": mt, "Rec.lang_type": code})
    doc = pdfium.PdfDocument(src)
    scale = dpi / 72.0
    res = {}
    for pi in [int(p) for p in pages.split(",") if p != ""]:
        page = doc[pi]
        w, h = page.get_size()
        r = engine(np.array(page.render(scale=scale).to_pil().convert("RGB")))
        words = []
        for pts, text, conf in zip(r.boxes if r.boxes is not None else [], r.txts or [], r.scores or []):
            xs = [float(p[0]) / scale for p in pts]
            ys = [float(p[1]) / scale for p in pts]
            if text.strip():
                words.append({"text": text, "bbox": [min(xs), h - max(ys), max(xs), h - min(ys)], "conf": float(conf)})
        res[str(pi)] = {"size": [w, h], "words": words}
    json.dump({"tool": "rapidocr", "version": f"{version('rapidocr')} PP-OCRv6 {size}", "pages": res}, open(out, "w"))


if __name__ == "__main__":
    a = sys.argv
    main(a[1], a[2], a[3], int(a[4]), a[5], a[6], *(a[7:8] or []))
