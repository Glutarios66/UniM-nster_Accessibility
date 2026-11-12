"""PaddleOCR 3 table recognition (PP-Structure: layout + table structure + OCR) -> tables with cells (isolated env).

usage: uv run --no-project --python 3.12 --exclude-newer 2026-10-23 --with paddleocr==3.7.0 \
       --with paddlepaddle==3.3.1 --with pypdfium2 python paddle_tables_runner.py IN.pdf OUT.json
Pages are rendered at 2x; the pipeline returns an HTML table per detected table; rowspan/colspan are read from it,
<th>/<thead> cells count as header (the model rarely emits them). Output as docling_tables_runner.py.
"""

import json
import os
import sys
from html.parser import HTMLParser
from importlib.metadata import version

os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

import numpy as np  # noqa: E402
import pypdfium2 as pdfium  # noqa: E402


class _Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.cell, self.thead = [], None, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "thead":
            self.thead = True
        elif tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self.cell = {"text": "", "cs": int(a.get("colspan") or 1), "rs": int(a.get("rowspan") or 1),
                         "header": tag == "th" or self.thead}

    def handle_endtag(self, tag):
        if tag == "thead":
            self.thead = False
        elif tag in ("td", "th") and self.cell is not None:
            if not self.rows:
                self.rows.append([])
            self.rows[-1].append(self.cell)
            self.cell = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["text"] += data


def cells_from_html(html: str) -> list:
    p = _Table()
    p.feed(html)
    occupied, cells = set(), []
    for r, row in enumerate(p.rows):
        c = 0
        for cell in row:
            while (r, c) in occupied:
                c += 1
            for dr in range(cell["rs"]):
                for dc in range(cell["cs"]):
                    occupied.add((r + dr, c + dc))
            cells.append({"r": r, "c": c, "rs": cell["rs"], "cs": cell["cs"], "text": cell["text"].strip(),
                          "header": cell["header"]})
            c += cell["cs"]
    return cells


def main(src: str, out: str) -> None:
    from paddleocr import TableRecognitionPipelineV2
    pipe = TableRecognitionPipelineV2(use_doc_orientation_classify=False, use_doc_unwarping=False)
    doc = pdfium.PdfDocument(src)
    scale = 2.0
    tables = []
    for pi in range(len(doc)):
        page = doc[pi]
        img = np.array(page.render(scale=scale).to_pil().convert("RGB"))[:, :, ::-1]
        for res in pipe.predict(img):
            for t in res.get("table_res_list") or []:
                tables.append({"page": pi, "bbox": None, "cells": cells_from_html(t.get("pred_html") or "")})
    json.dump({"tool": "paddle-table-v2", "version": version("paddleocr"), "tables": tables}, open(out, "w"),
              ensure_ascii=False)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
