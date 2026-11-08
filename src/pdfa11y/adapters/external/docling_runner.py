"""Docling layout + reading order -> regions JSON (runs in an isolated environment, see adapters/structure/external.py).

usage: python docling_runner.py IN.pdf OUT.json
Output: {"tool": "docling", "version": ..., "pages": {"<page index>": [{"role", "bbox": [x0, y0, x1, y1] (PDF points,
origin bottom-left), "level", "text", "group"}]}} - regions per page in Docling's reading order.
"""

import json
import sys
from importlib.metadata import version

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import CoordOrigin

ROLE = {"title": "title", "section_header": "heading", "text": "paragraph", "paragraph": "paragraph",
        "list_item": "list_item", "caption": "caption", "picture": "figure", "chart": "figure", "table": "table",
        "page_header": "header", "page_footer": "footer", "footnote": "footnote", "formula": "formula",
        "code": "paragraph", "document_index": "table", "reference": "paragraph", "checkbox_selected": "paragraph",
        "checkbox_unselected": "paragraph", "form": "paragraph", "key_value_region": "paragraph"}


def main(src: str, out: str) -> None:
    opts = PdfPipelineOptions()
    opts.do_ocr = False                 # the text comes from the PDF itself (pdfa11y has its own OCR stage)
    opts.do_table_structure = False     # cells come from pdfa11y's deterministic table extractor
    conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
    doc = conv.convert(src).document
    pages: dict[str, list] = {}
    for item, _level in doc.iterate_items():
        label = str(getattr(item, "label", "")).split(".")[-1].lower()
        role = ROLE.get(label)
        if role is None:
            continue
        parent = getattr(item, "parent", None)
        group = getattr(parent, "cref", None) if role == "list_item" else None
        for prov in getattr(item, "prov", []) or []:
            h = doc.pages[prov.page_no].size.height
            bb = prov.bbox
            if bb.coord_origin != CoordOrigin.BOTTOMLEFT:
                bb = bb.to_bottom_left_origin(page_height=h)
            pages.setdefault(str(prov.page_no - 1), []).append({
                "role": role, "bbox": [bb.l, bb.b, bb.r, bb.t], "level": int(getattr(item, "level", 0) or 0),
                "text": (getattr(item, "text", "") or "")[:200], "group": group})
    json.dump({"tool": "docling", "version": version("docling"), "pages": pages}, open(out, "w"), ensure_ascii=False)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
