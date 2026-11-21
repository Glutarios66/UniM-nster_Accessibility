"""IR schema: JSON round trip, validation rules, migration."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pdfa11y.ir.models import IR_SCHEMA_VERSION
from pdfa11y.ir.io import IRVersionError, ir_from_json, ir_to_json, migrate
from pdfa11y.ir.models import BBox, ContentRef, DocumentIR, Element, PageIR, Role, SourceInfo, TableCellInfo, TextSpan
from pdfa11y.ir.validation import validate_ir


def _doc() -> DocumentIR:
    src = SourceInfo(filename="x.pdf", sha256="0" * 64, size_bytes=1, pdf_version="1.7", page_count=1)
    page = PageIR(index=0, width=600, height=800, mediabox=(0, 0, 600, 800), content_op_count=10)
    page.spans = [TextSpan(id="p0-s0", page=0, op_index=3, char_start=0, char_end=5, text="Hello",
                           bbox=BBox(x0=10, y0=10, x1=50, y1=20))]
    doc = DocumentIR(ir_id="ir-test", source=src, pages=[page])
    root = Element(id="e1", role=Role.DOCUMENT, children=["e2"])
    p = Element(id="e2", role=Role.P, parent_id="e1", content=[ContentRef(kind="span", ref_id="p0-s0", page=0)],
                pages=[0], reading_order=0)
    doc.elements = {"e1": root, "e2": p}
    doc.root_id = "e1"
    return doc


def test_roundtrip_is_stable():
    doc = _doc()
    a = ir_to_json(doc)
    b = ir_to_json(ir_from_json(a))
    assert a == b
    assert json.loads(a)["schema_version"] == doc.schema_version


def test_valid_doc_passes():
    assert validate_ir(_doc()).ok


def test_duplicate_ids_and_unresolved_refs():
    doc = _doc()
    doc.pages[0].spans.append(doc.pages[0].spans[0].model_copy())
    doc.elements["e2"].content.append(ContentRef(kind="span", ref_id="missing", page=0))
    errs = validate_ir(doc).errors
    assert any("duplicate primitive id" in e for e in errs)
    assert any("unresolved span ref missing" in e for e in errs)


def test_cycle_and_orphans_detected():
    doc = _doc()
    doc.elements["e2"].children = ["e1"]
    doc.elements["e1"].parent_id = "e2"
    assert any("cycle" in e or "orphan" in e or "parent" in e for e in validate_ir(doc).errors)


def test_exclusive_content_ownership():
    doc = _doc()
    doc.elements["e3"] = Element(id="e3", role=Role.P, parent_id="e1",
                                 content=[ContentRef(kind="span", ref_id="p0-s0", page=0)], reading_order=1)
    doc.elements["e1"].children.append("e3")
    assert any("owned by both" in e for e in validate_ir(doc).errors)


def test_table_cell_out_of_range():
    doc = _doc()
    doc.elements["t"] = Element(id="t", role=Role.TABLE, parent_id="e1", table_shape=(1, 1), children=["r"])
    doc.elements["r"] = Element(id="r", role=Role.TR, parent_id="t", children=["c"])
    doc.elements["c"] = Element(id="c", role=Role.TD, parent_id="r", table_cell=TableCellInfo(row=0, col=3))
    doc.elements["e1"].children.append("t")
    assert any("span outside" in e for e in validate_ir(doc).errors)


def test_op_index_outside_content():
    doc = _doc()
    doc.pages[0].spans[0].op_index = 99
    assert any("op_index" in e for e in validate_ir(doc).errors)


def test_migration_and_unknown_version():
    raw = json.loads(ir_to_json(_doc()))
    raw["schema_version"] = "0.9.0"
    raw["routing"] = raw.pop("decisions")
    out = migrate(raw)  # 0.9 -> 1.0 -> 1.1 -> 1.2 (current)
    assert out["schema_version"] == IR_SCHEMA_VERSION and "decisions" in out and "routing" not in out
    with pytest.raises(IRVersionError):
        migrate({"schema_version": "7.0.0"})


def test_real_ir_from_pipeline_validates(fixtures_dir: Path, svc):
    rs = svc.process_file(fixtures_dir / "pilot" / "report_figure.pdf", "baseline", {"no_cache": True})
    ir_path = svc.artifact_path(rs.run_id, "ir")
    ir = ir_from_json(ir_path.read_text())
    v = validate_ir(ir)
    assert v.ok, v.errors
    assert ir_to_json(ir) == ir_to_json(ir_from_json(ir_to_json(ir)))
