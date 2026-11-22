"""D72: table structure on OCR pages with TableFormer (IBM, MIT; through Docling, isolated environment, no GenAI).

On a scanned page the ruling lines of a table are part of the image, so the rule-based detector (pdfplumber lines)
finds nothing and the table ends up as one paragraph (Mietvertrag.pdf p. 33: "Verbrauchserfassung - Heizung und
Warmwasser", 6 x 9 cells). Here Docling's layout model finds the tables of the OCR pages and TableFormer (accurate
mode) their cells, with row/column spans and column/row header flags. Nothing of its text is used: every OCR text
segment of pdfa11y (``tables.page_segments``) goes to the cell whose box holds its centre (or overlaps it most), and
the table is built by the same checked code as the GenAI tables (D31): rows top to bottom, cells left to right, owners
paragraphs/lists/headings, a drawn cue (a scanned page is one). Pages: those whose text is mostly an OCR layer
(invisible text); born-digital pages keep the rule-based and GenAI table steps.

Measured on Mietvertrag.pdf (34 scanned pages, macOS arm64): 12 s for all pages, 5 tables (p. 6, 7 twice, 11, 33);
the ruled form of p. 27 was not taken for a table.
"""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Optional

from pdfa11y.adapters.ai.tables import (
    OWNER_ROLES, CellOut, GenAITables, GenAITablesParams, Segment, TableOut, page_segments,
)
from pdfa11y.adapters.structure.external import UV_ISOLATED, _run_isolated
from pdfa11y.adapters.structure.tree_ops import assign_reading_order, resequence_content
from pdfa11y.ir.models import BBox, DocumentIR, Provenance, Role
from pdfa11y.ports.stage import Stage, StageResult, StageStatus

HEADING_ROLES = {Role.H1, Role.H2, Role.H3, Role.H4, Role.H5, Role.H6}


class TableFormerParams(GenAITablesParams):
    min_ocr_share: float = 0.5   # a page counts as OCR page if at least this share of its text spans is invisible
    min_rows: int = 2
    min_cols: int = 2
    min_filled_cells: int = 4    # cells that receive text
    timeout_s: int = 1200


def ocr_pages(ir: DocumentIR, share: float) -> list[int]:
    out = []
    for p in ir.pages:
        spans = [s for s in p.spans if s.text.strip()]
        if spans and sum(1 for s in spans if s.invisible) >= share * len(spans):
            out.append(p.index)
    return out


def _cell_of(seg: Segment, cells: list[tuple[BBox, dict]]) -> Optional[dict]:
    cx, cy = seg.bbox.cx, seg.bbox.cy
    best, area = None, 0.0
    for bb, c in cells:
        if bb.x0 - 1 <= cx <= bb.x1 + 1 and bb.y0 - 1 <= cy <= bb.y1 + 1:
            return c
        ov = bb.intersection_area(seg.bbox)
        if ov > area:
            best, area = c, ov
    return best if area >= 0.5 * max(seg.bbox.area, 1e-6) else None


def rows_from_tableformer(t: dict, segs: list[Segment]) -> tuple[list[list[CellOut]], int]:
    """TableFormer cells -> rows of CellOut with pdfa11y segment ids (cells in reading order of their start)."""
    tb = BBox(x0=t["bbox"][0], y0=t["bbox"][1], x1=t["bbox"][2], y1=t["bbox"][3])
    cells = [c for c in t["cells"] if c.get("bbox")]
    boxes = [(BBox(x0=c["bbox"][0], y0=c["bbox"][1], x1=c["bbox"][2], y1=c["bbox"][3]), c) for c in cells]
    ids: dict[int, list[str]] = defaultdict(list)
    for s in segs:
        if not (tb.x0 - 2 <= s.bbox.cx <= tb.x1 + 2 and tb.y0 - 2 <= s.bbox.cy <= tb.y1 + 2):
            continue
        c = _cell_of(s, boxes)
        if c is not None:
            ids[id(c)].append(s.id)
    by_row: dict[int, list[dict]] = defaultdict(list)
    for c in t["cells"]:
        by_row[c["r"]].append(c)
    # header cells by whole rows/columns: TableFormer flags single amounts ("670,00 Euro") as headers now and then.
    # Column headers: the leading rows in which every cell is flagged; row headers: the first column when most of
    # its cells below those rows are flagged
    head_rows = 0
    while head_rows < t["rows"] - 1 and by_row.get(head_rows) and all(c["col_header"] for c in by_row[head_rows]):
        head_rows += 1
    first_col = [c for c in t["cells"] if c["c"] == 0 and c["r"] >= head_rows]
    row_heads = bool(first_col) and sum(1 for c in first_col if c["row_header"] or c["col_header"]) > len(first_col) / 2
    if not head_rows and not row_heads and not any(c["col_header"] or c["row_header"] for c in t["cells"]) \
            and by_row.get(0) and not any(ch.isdigit() for c in by_row[0] for ch in c["text"]):
        # nothing flagged: a first row of words only ("ID | Variable | Result", GPT.pdf p. 13) is the header row, as
        # for ruled tables of the rule-based detector; a first row with amounts or dates is data
        head_rows = 1
    rows: list[list[CellOut]] = []
    covered: set[tuple[int, int]] = set()
    for r in range(t["rows"]):
        row = []
        for c in sorted(by_row.get(r, []), key=lambda c: c["c"]):
            if (r, c["c"]) in covered:
                continue
            for dr in range(max(1, c["rs"])):
                for dc in range(max(1, c["cs"])):
                    covered.add((r + dr, c["c"] + dc))
            row.append(CellOut(ids=ids.get(id(c), []), header=r < head_rows or (row_heads and c["c"] == 0),
                               colspan=max(1, c["cs"]), rowspan=max(1, c["rs"])))
        rows.append(row)
    filled = sum(1 for row in rows for c in row if c.ids)
    return [r for r in rows if r], filled


class TableFormerTables(GenAITables):
    name = "tableformer_tables"
    stage = Stage.STRUCTURE
    version = "1.0"
    description = ("TableFormer (Docling, MIT; local model, no GenAI) finds tables and their cells on OCR pages; "
                   "pdfa11y's OCR segments are placed into the cells (D72).")
    requires = ("docling",)
    uses_genai = False
    deterministic = True
    Params = TableFormerParams
    owner_roles = OWNER_ROLES | HEADING_ROLES  # a table's header bar on a scan is often taken for a heading
    table_source = "tableformer"
    check_geometry = False  # the cell grid comes from the model

    def run(self, ir: Optional[DocumentIR], ctx, params: TableFormerParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        counts: dict[str, int] = defaultdict(int)
        pages = ocr_pages(ir, params.min_ocr_share)
        counts["ocr_pages"] = len(pages)
        if not pages:
            return StageResult(ir=ir, status=StageStatus.SKIPPED, counts=dict(counts), summary="no OCR pages")
        t0 = time.monotonic()
        data = _run_isolated("PDFA11Y_DOCLING_CMD", UV_ISOLATED + ["--with", "docling==2.142.0", "python"],
                             "docling_runner.py", [str(ctx.working_pdf), "tables", str(min(pages) + 1),
                                                   str(max(pages) + 1)], params.timeout_s)
        prov = Provenance(stage="structure", adapter=self.name, adapter_version=self.version,
                          method="external:docling-tableformer", model=f"TableFormer (docling {data.get('version', '?')})")
        wanted = set(pages)
        for t in data.get("tables", []):
            pi = t["page"]
            if pi not in wanted or not t.get("bbox"):
                continue
            counts["detected"] += 1
            segs = page_segments(ir, pi, params.segment_gap)
            rows, filled = rows_from_tableformer(t, segs)
            ncols = max((sum(c.colspan for c in r) for r in rows), default=0)
            if len(rows) < params.min_rows or ncols < params.min_cols or filled < params.min_filled_cells:
                counts["rejected"] += 1
                ir.add_decision(stage="structure", rule="tableformer.table.rejected", outcome="rejected",
                                reason=f"{len(rows)}x{ncols}, {filled} cells with text (min {params.min_rows}x"
                                       f"{params.min_cols}, {params.min_filled_cells} cells)",
                                features={"page": pi})
                continue
            outcome, reason = self._apply(ir, pi, segs, TableOut(confidence=0.9, rows=[{"cells": r} for r in rows]),
                                          params, prov)
            counts[outcome] += 1
            ir.add_decision(stage="structure", rule=f"tableformer.table.{outcome}", outcome=outcome, reason=reason,
                            features={"page": pi, "rows": len(rows), "cols": ncols, "filled_cells": filled})
        if counts.get("accepted") or counts.get("replaced"):
            resequence_content(ir)
            assign_reading_order(ir)
        counts["seconds"] = round(time.monotonic() - t0, 1)
        c = dict(counts)
        return StageResult(ir=ir, status=StageStatus.OK, counts=c,
                           summary=", ".join(f"{k}={v}" for k, v in sorted(c.items())))
