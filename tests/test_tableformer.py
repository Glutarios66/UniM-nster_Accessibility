"""D72: TableFormer cells -> table rows with pdfa11y's own OCR segments; D72 GenAI table ids made robust."""

from __future__ import annotations

from pdfa11y.adapters.ai.tables import CellOut, GenAITables, Segment
from pdfa11y.adapters.structure.tableformer import rows_from_tableformer
from pdfa11y.ir.models import BBox, TextSpan


def _seg(sid, text, x0, y0, x1, y1):
    s = TextSpan(id=f"sp{sid}", page=0, op_index=0, char_start=0, char_end=len(text), text=text,
                 bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y1), font_size=10)
    return Segment(sid, [s])


def _cell(r, c, x0, x1, y0, y1, text="", rs=1, cs=1, ch=False, rh=False):
    return {"r": r, "c": c, "rs": rs, "cs": cs, "col_header": ch, "row_header": rh, "text": text,
            "bbox": [x0, y0, x1, y1]}


def test_segments_go_to_the_cell_that_holds_their_centre_and_header_rules():
    t = {"bbox": [0, 0, 200, 60], "rows": 3, "cols": 2, "cells": [
        _cell(0, 0, 0, 100, 40, 60, "ID"), _cell(0, 1, 100, 200, 40, 60, "Result"),
        _cell(1, 0, 0, 100, 20, 40, "R1"), _cell(1, 1, 100, 200, 20, 40, "German"),
        _cell(2, 0, 0, 100, 0, 20, "R2"), _cell(2, 1, 100, 200, 0, 20, "Diagram")]}
    segs = [_seg("s0", "ID", 5, 45, 30, 55), _seg("s1", "Result", 105, 45, 150, 55), _seg("s2", "R1", 5, 25, 20, 35),
            _seg("s3", "German", 105, 25, 160, 35), _seg("s4", "R2", 5, 5, 20, 15), _seg("s5", "Diagram", 105, 5, 160, 15),
            _seg("s6", "outside", 300, 5, 350, 15)]
    rows, filled = rows_from_tableformer(t, segs)
    assert filled == 6 and [c.ids for c in rows[1]] == [["s2"], ["s3"]]
    assert [c.header for c in rows[0]] == [True, True] and not any(c.header for c in rows[1])  # words-only first row
    t["cells"][0]["text"], t["cells"][1]["text"] = "Grundmiete", "739,73 €"
    rows, _ = rows_from_tableformer(t, segs)
    assert not any(c.header for r in rows for c in r)                                         # amounts: data row
    for c in t["cells"]:  # a single flagged amount does not make a header; a flagged first column does
        c["row_header"] = c["c"] == 0
    t["cells"][3]["col_header"] = True
    rows, _ = rows_from_tableformer(t, segs)
    assert [c.header for r in rows for c in r] == [True, False, True, False, True, False]


def test_repeated_segment_in_the_next_cell_is_a_column_span():
    by_id = {"a": 1, "b": 1, "c": 1}
    rows, why, fixed = GenAITables._normalise([[CellOut(ids=["a"]), CellOut(ids=["a"]), CellOut(ids=["b"])],
                                               [CellOut(ids=["c"]), CellOut(ids=["b"])]], by_id)
    assert why is None and rows[0][0].colspan == 2 and len(rows[0]) == 2
    assert rows[1][1].ids == [] and fixed == 2                       # "b" stays in its first cell
    assert GenAITables._normalise([[CellOut(ids=["x", "y"])], [CellOut(ids=["a"])]], by_id)[1]  # too many unknown
