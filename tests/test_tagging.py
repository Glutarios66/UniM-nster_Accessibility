"""Grounded extraction, content tagging, structure-tree references and visual preservation."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pytest
from reportlab.pdfgen import canvas

from pdfa11y.adapters.ai.render import page_pixels
from pdfa11y.adapters.layout.grounded import iter_page_primitives
from pdfa11y.adapters.validation.structural import run_structural_checks
from pdfa11y.adapters.writer.content_tagger import Owner, TextClaim, tag_page
from pdfa11y.devtools.inspect import structure_tree


def _text_of(prims, op):
    return "".join(g.text for g in prims.glyphs if g.op_index == op)


def test_glyphs_are_grounded_to_operators(tmp_path: Path):
    f = tmp_path / "a.pdf"
    c = canvas.Canvas(str(f))
    c.setFont("Helvetica", 12)
    c.drawString(72, 700, "First line")
    c.drawString(72, 680, "Second line")
    c.save()
    prims = next(iter_page_primitives(f))
    with pikepdf.open(f) as pdf:
        ops = list(pikepdf.parse_content_stream(pdf.pages[0]))
    shows = [i for i, o in enumerate(ops) if str(o.operator) == "Tj"]
    assert [_text_of(prims, i) for i in shows] == ["First line", "Second line"]
    for i in shows:  # operand bytes really are the glyphs pdfminer attributed to the op
        assert bytes(ops[i].operands[0]).decode("latin-1") == _text_of(prims, i)


def _bullet_pdf(path: Path) -> Path:
    c = canvas.Canvas(str(path))
    c.setFont("Helvetica", 12)
    c.drawString(72, 700, "* Item text in one operator")
    c.save()
    return path


def test_text_operator_split_preserves_rendering(tmp_path: Path):
    src = _bullet_pdf(tmp_path / "b.pdf")
    prims = next(iter_page_primitives(src))
    op = next(g.op_index for g in prims.glyphs)
    n = sum(1 for g in prims.glyphs if g.op_index == op)
    lbl, body = Owner("S", "lbl", "Lbl"), Owner("S", "body", "LBody")
    with pikepdf.open(src) as pdf:
        page = pdf.pages[0]
        ops = list(pikepdf.parse_content_stream(page))
        res = tag_page(ops, {op: [TextClaim(0, 1, lbl, 0), TextClaim(2, n, body, 1)]}, {}, prims.char_maps)
        assert res.split_ops == 1 and res.unsplittable_conflicts == 0
        page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(res.ops))
        out = tmp_path / "b_out.pdf"
        pdf.save(out)
    # identical pixels and the two MCIDs carry the expected text
    a, b = page_pixels(src, 0), page_pixels(out, 0)
    assert a.tobytes() == b.tobytes()
    after = next(iter_page_primitives(out))
    by_mcid: dict = {}
    for g in after.glyphs:
        by_mcid[g.existing_mcid] = by_mcid.get(g.existing_mcid, "") + g.text
    assert by_mcid[0].strip() == "*" and by_mcid[1].startswith("Item")


def test_marked_content_never_crosses_q_or_bt(tmp_path: Path):
    src = _bullet_pdf(tmp_path / "c.pdf")
    prims = next(iter_page_primitives(src))
    with pikepdf.open(src) as pdf:
        ops = list(pikepdf.parse_content_stream(pdf.pages[0]))
        res = tag_page(ops, {}, {}, prims.char_maps)  # everything -> default artifact
    depth_at_open = []
    nest = 0
    for o in res.ops:
        name = str(o.operator)
        if name in ("q", "BT"):
            nest += 1
        elif name in ("Q", "ET"):
            assert not depth_at_open or depth_at_open[-1] < nest, "EMC missing before Q/ET"
            nest -= 1
        elif name in ("BMC", "BDC"):
            depth_at_open.append(nest)
        elif name == "EMC":
            assert depth_at_open.pop() == nest
    assert not depth_at_open


@pytest.fixture(scope="module")
def baseline_run(fixtures_dir, tmp_path_factory):
    from pdfa11y.application.services import Service
    svc = Service()
    rs = svc.process_file(fixtures_dir / "pilot" / "report_figure.pdf", "baseline", {"no_cache": True})
    return svc, rs


def test_output_has_struct_tree_and_consistent_parent_tree(baseline_run):
    svc, rs = baseline_run
    assert rs.output_pdf and rs.output_pdf.exists()
    with pikepdf.open(rs.output_pdf) as pdf:
        assert "/StructTreeRoot" in pdf.Root and pdf.Root.MarkInfo.Marked
        assert all("/StructParents" in p.obj for p in pdf.pages)
    checks = {c.check_id: c for c in run_structural_checks(rs.output_pdf)}
    s03 = checks["S03"]
    assert s03.status.value == "pass", s03.measured
    assert s03.measured["content_mcids"] == s03.measured["tree_mcids"] > 20
    assert checks["S04"].measured["untagged"] == 0


def test_heading_text_is_grounded(baseline_run):
    _, rs = baseline_run
    info = structure_tree(rs.output_pdf)

    def collect(n, acc):
        if n["role"].startswith("H"):
            acc.append((n["role"], " ".join(k["text"] for k in n["kids"] if "mcid" in k)))
        for k in n["kids"]:
            if "role" in k:
                collect(k, acc)
        return acc
    heads = collect(info["tree"][0], [])
    assert heads[0] == ("H1", "Accessible Reporting Guidelines")
    assert ("H2", "1 Introduction") in heads and ("H3", "1.1 Scope") in heads


def test_visual_appearance_and_text_preserved(baseline_run, fixtures_dir):
    _, rs = baseline_run
    src = fixtures_dir / "pilot" / "report_figure.pdf"
    for i in range(2):
        assert page_pixels(src, i).tobytes() == page_pixels(rs.output_pdf, i).tobytes()
    t_src = "".join(g.text for p in iter_page_primitives(src) for g in p.glyphs)
    t_out = "".join(g.text for p in iter_page_primitives(rs.output_pdf) for g in p.glyphs)
    assert t_src == t_out


def test_changed_semantics_visible_in_pdf(baseline_run, tmp_path):
    """Deliberately change a figure's /Alt and a paragraph's role in the IR, rerun the writer."""
    from pdfa11y.ir.io import load_ir, save_ir
    from pdfa11y.ir.models import Role
    svc, rs = baseline_run
    ir = load_ir(svc.artifact_path(rs.run_id, "ir"))
    fig = next(e for e in ir.elements.values() if e.role == Role.FIGURE)
    para = next(e for e in ir.elements.values() if e.role == Role.P and e.text.startswith("The main contributions"))
    fig.alt = "TEST-ALT: bar chart, five quarters"
    para.role = Role.H4
    edited = tmp_path / "edited.json"
    save_ir(ir, edited)
    new = svc.rerun(rs.run_id, "enrich", ir_override=str(edited))
    rs2 = svc.execute_run(new.id)
    assert rs2.status in ("succeeded", "partial")
    tree = structure_tree(rs2.output_pdf)
    flat = []

    def walk(n):
        flat.append(n)
        for k in n["kids"]:
            if "role" in k:
                walk(k)
    walk(tree["tree"][0])
    assert any(n["role"] == "Figure" and n.get("alt") == "TEST-ALT: bar chart, five quarters" for n in flat)
    assert any(n["role"] == "H4" and "The main contributions" in " ".join(k.get("text", "") for k in n["kids"]) for n in flat)
