"""PaddleOCR 3 (Apache-2.0): text recognition (PP-OCRv5) or layout detection (PP-DocLayout) -> JSON (isolated env).

usage: python paddle_runner.py IN.pdf OUT.json ocr     PAGES DPI LANG
       python paddle_runner.py IN.pdf OUT.json layout  MODEL CONF [PAGES]   (PAGES: "0,3,5"; default all)
       python paddle_runner.py IN.pdf OUT.json formula BOXES.json DPI MODEL
         (BOXES.json: {"<id>": {"page": i, "bbox": [x0, y0, x1, y1]}} in points of the rendered box, origin
          bottom-left -> {"items": {"<id>": {"latex": ...}}}; needs paddleocr[doc-parser])
Models are cached under PADDLE_PDX_CACHE_HOME (set by pdfa11y to var/models/paddle).
ocr output:    as easyocr_runner.py
layout output: as doclayout_yolo_runner.py (unordered regions; pdfa11y orders them by XY-cut)
"""

import json
import os
import sys
from importlib.metadata import version

os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
# oneDNN (Paddle's default on x86 CPUs) cannot run PP-OCRv5 and PP-DocLayout in Paddle 3.3.1 ("ConvertPirAttribute2
# RuntimeAttribute not support [pir::ArrayAttribute<pir::DoubleAttribute>]", university VM 2026-11-14, R-24). Both use
# the plain Paddle CPU mode, which ARM Macs use anyway (identical output there). PP-FormulaNet runs with oneDNN.
ENABLE_ONEDNN = False

import numpy as np  # noqa: E402
import pypdfium2 as pdfium  # noqa: E402

LAYOUT_ROLE = {"doc_title": "title", "paragraph_title": "heading", "text": "paragraph", "abstract": "paragraph",
               "content": "paragraph", "reference": "paragraph", "reference_content": "paragraph",
               "aside_text": "paragraph", "algorithm": "paragraph", "image": "figure", "chart": "figure",
               "seal": "figure", "figure_title": "caption", "table_title": "caption", "chart_title": "caption",
               "formula": "formula", "table": "table", "footnote": "footnote", "vision_footnote": "footnote",
               "header": "header", "header_image": "header", "footer": "footer", "footer_image": "footer",
               "number": "abandon", "formula_number": None}


def _img(page, scale):
    return np.array(page.render(scale=scale).to_pil().convert("RGB"))[:, :, ::-1]  # BGR like cv2


def ocr(src, out, pages, dpi, lang):
    from paddleocr import PaddleOCR
    engine = PaddleOCR(lang=lang, use_doc_orientation_classify=False, use_doc_unwarping=False,
                       use_textline_orientation=False, enable_mkldnn=ENABLE_ONEDNN)
    doc = pdfium.PdfDocument(src)
    scale = dpi / 72.0
    res = {}
    for pi in [int(p) for p in pages.split(",") if p != ""]:
        page = doc[pi]
        w, h = page.get_size()
        words = []
        for r in engine.predict(_img(page, scale)):
            for text, conf, box in zip(r["rec_texts"], r["rec_scores"], r["rec_boxes"]):
                x0, y0, x1, y1 = [float(v) / scale for v in box]
                if text.strip():
                    words.append({"text": text, "bbox": [x0, h - y1, x1, h - y0], "conf": float(conf)})
        res[str(pi)] = {"size": [w, h], "words": words}
    json.dump({"tool": "paddleocr", "version": version("paddleocr"), "pages": res}, open(out, "w"))


def layout(src, out, model, conf, only=None):
    from paddleocr import LayoutDetection
    det = LayoutDetection(model_name=model, enable_mkldnn=ENABLE_ONEDNN)
    doc = pdfium.PdfDocument(src)
    scale = 2.0
    pages = {}
    for pi in (range(len(doc)) if only is None else only):
        page = doc[pi]
        w, h = page.get_size()
        regs = []
        for r in det.predict(_img(page, scale), batch_size=1, layout_nms=True, threshold=conf):
            for b in r["boxes"]:
                role = LAYOUT_ROLE.get(b["label"], "paragraph")
                if role is None:
                    continue
                x0, y0, x1, y1 = [float(v) / scale for v in b["coordinate"]]
                if role == "abandon":  # page numbers
                    role = "header" if (y0 + y1) / 2 < h / 2 else "footer"
                regs.append({"role": role, "bbox": [x0, h - y1, x1, h - y0], "level": 0, "text": "",
                             "confidence": round(float(b["score"]), 3), "class": b["label"]})
        pages[str(pi)] = regs
    json.dump({"tool": "paddleocr-layout", "version": f"{version('paddleocr')} {model}", "pages": pages}, open(out, "w"))


def formula(src, out, boxes_json, dpi, model):
    from paddleocr import FormulaRecognition
    rec = FormulaRecognition(model_name=model)
    boxes = json.load(open(boxes_json))
    doc = pdfium.PdfDocument(src)
    scale = dpi / 72.0
    renders = {}
    items = {}
    for k, b in boxes.items():
        pi = int(b["page"])
        if pi not in renders:
            page = doc[pi]
            renders[pi] = (page.render(scale=scale).to_pil().convert("RGB"), page.get_size()[1])
        img, h = renders[pi]
        x0, y0, x1, y1 = b["bbox"]
        pad = 4
        crop = img.crop((max(0, (x0 - pad) * scale), max(0, (h - y1 - pad) * scale), (x1 + pad) * scale,
                         (h - y0 + pad) * scale))
        r = list(rec.predict(np.array(crop)[:, :, ::-1], batch_size=1))[0]
        items[k] = {"latex": r["rec_formula"]}
    json.dump({"tool": "pp-formulanet", "version": f"{version('paddleocr')} {model}", "items": items}, open(out, "w"))


if __name__ == "__main__":
    a = sys.argv
    if a[3] == "ocr":
        ocr(a[1], a[2], a[4], int(a[5]), a[6])
    elif a[3] == "formula":
        formula(a[1], a[2], a[4], int(a[5]), a[6])
    else:
        layout(a[1], a[2], a[4], float(a[5]), [int(p) for p in a[6].split(",") if p != ""] if len(a) > 6 else None)
