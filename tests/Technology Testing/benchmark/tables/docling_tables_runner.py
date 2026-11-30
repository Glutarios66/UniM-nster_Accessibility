import json
import sys
from importlib.metadata import version

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import CoordOrigin


def main(src: str, out: str, mode: str, ocr: str) -> None:
    opts = PdfPipelineOptions()
    opts.do_ocr = ocr == "1"
    opts.do_table_structure = True
    opts.table_structure_options.mode = TableFormerMode.ACCURATE if mode == "accurate" else TableFormerMode.FAST
    opts.table_structure_options.do_cell_matching = True
    conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
    doc = conv.convert(src).document
    tables = []
    for t in doc.tables:
        prov = t.prov[0] if t.prov else None
        page, bbox = None, None
        if prov is not None:
            page = prov.page_no - 1
            bb = prov.bbox
            if bb.coord_origin != CoordOrigin.BOTTOMLEFT:
                bb = bb.to_bottom_left_origin(page_height=doc.pages[prov.page_no].size.height)
            bbox = [bb.l, bb.b, bb.r, bb.t]
        cells = [{"r": c.start_row_offset_idx, "c": c.start_col_offset_idx,
                  "rs": max(1, c.end_row_offset_idx - c.start_row_offset_idx),
                  "cs": max(1, c.end_col_offset_idx - c.start_col_offset_idx),
                  "text": c.text or "", "header": bool(c.column_header or c.row_header)}
                 for c in t.data.table_cells]
        tables.append({"page": page, "bbox": bbox, "cells": cells})
    json.dump({"tool": f"docling-{mode}{'-ocr' if ocr == '1' else ''}", "version": version("docling"), "tables": tables},
              open(out, "w"), ensure_ascii=False)


if __name__ == "__main__":
    main(*sys.argv[1:5])
