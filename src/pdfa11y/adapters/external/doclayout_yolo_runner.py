"""DocLayout-YOLO page layout detection -> regions JSON (isolated environment; AGPL-3.0 tool in its own process).

usage: python doclayout_yolo_runner.py IN.pdf OUT.json WEIGHTS.pt [IMGSZ] [CONF]
The weights file must be provided by the user (it is a pickle: loading it executes code - only use a file whose
origin you trust). Output format as docling_runner.py; regions are unordered (pdfa11y orders them by XY-cut).
"""

import json
import sys
from importlib.metadata import version

import pypdfium2 as pdfium
from doclayout_yolo import YOLOv10

ROLE = {"title": "heading", "plain text": "paragraph", "abandon": "abandon", "figure": "figure",
        "figure_caption": "caption", "table": "table", "table_caption": "caption", "table_footnote": "footnote",
        "isolate_formula": "formula", "formula_caption": "caption"}


def main(src: str, out: str, weights: str, imgsz: int = 1024, conf: float = 0.2) -> None:
    model = YOLOv10(weights)
    doc = pdfium.PdfDocument(src)
    pages: dict[str, list] = {}
    for pi in range(len(doc)):
        page = doc[pi]
        w, h = page.get_size()
        scale = 2.0
        img = page.render(scale=scale).to_pil().convert("RGB")
        res = model.predict(img, imgsz=imgsz, conf=conf, verbose=False)[0]
        regs = []
        for box, cls, cf in zip(res.boxes.xyxy.tolist(), res.boxes.cls.tolist(), res.boxes.conf.tolist()):
            name = res.names[int(cls)]
            role = ROLE.get(name, "paragraph")
            x0, y0, x1, y1 = [v / scale for v in box]       # image pixels (origin top-left) -> points
            if role == "abandon":                            # running headers/footers/page numbers
                role = "header" if (y0 + y1) / 2 < h / 2 else "footer"
            regs.append({"role": role, "bbox": [x0, h - y1, x1, h - y0], "level": 0, "text": "",
                         "confidence": round(float(cf), 3), "class": name})
        pages[str(pi)] = regs
    json.dump({"tool": "doclayout-yolo", "version": version("doclayout-yolo"), "pages": pages}, open(out, "w"))


if __name__ == "__main__":
    a = sys.argv
    main(a[1], a[2], a[3], int(a[4]) if len(a) > 4 else 1024, float(a[5]) if len(a) > 5 else 0.2)
