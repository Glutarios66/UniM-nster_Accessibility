"""EasyOCR (Apache-2.0) word recognition -> words JSON (isolated environment).

usage: python easyocr_runner.py IN.pdf OUT.json PAGES DPI LANGS MODEL_DIR
PAGES: comma-separated 0-based page indices; LANGS: EasyOCR codes, e.g. de,en.
Output: {"tool", "version", "pages": {"<i>": {"size": [w, h], "words": [{"text", "bbox": [x0, y0, x1, y1], "conf"}]}}}
bbox in points of the rendered (crop) box, origin bottom-left; conf 0..1.
"""

import json
import sys
from importlib.metadata import version

import numpy as np
import pypdfium2 as pdfium
import easyocr


def main(src, out, pages, dpi, langs, model_dir):
    reader = easyocr.Reader(langs.split(","), gpu=False, model_storage_directory=model_dir, verbose=False)
    doc = pdfium.PdfDocument(src)
    scale = dpi / 72.0
    res = {}
    for pi in [int(p) for p in pages.split(",") if p != ""]:
        page = doc[pi]
        w, h = page.get_size()
        img = np.array(page.render(scale=scale).to_pil().convert("RGB"))
        words = []
        for pts, text, conf in reader.readtext(img, detail=1, paragraph=False):
            xs = [p[0] / scale for p in pts]
            ys = [p[1] / scale for p in pts]
            words.append({"text": text, "bbox": [min(xs), h - max(ys), max(xs), h - min(ys)], "conf": float(conf)})
        res[str(pi)] = {"size": [w, h], "words": words}
    json.dump({"tool": "easyocr", "version": version("easyocr"), "pages": res}, open(out, "w"))


if __name__ == "__main__":
    a = sys.argv
    main(a[1], a[2], a[3], int(a[4]), a[5], a[6])
