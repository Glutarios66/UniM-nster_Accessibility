"""ADR-0016: UND-03-D2 1.1.0 - word gaps under an /ActualText with spaces are covered; without spaces they still fail."""

from __future__ import annotations

import pikepdf

from conftest import rule


def _with_actual_text(src, dst, spaced: bool):
    """Every structure element that holds MCIDs gets an /ActualText: the visible words with spaces, or glued."""
    with pikepdf.open(src) as pdf:
        texts = {}
        for page in pdf.pages:
            mcid, buf = None, {}
            for operands, op in pikepdf.parse_content_stream(page):
                o = str(op)
                if o == "BDC" and isinstance(operands[1], pikepdf.Dictionary) and "/MCID" in operands[1]:
                    mcid = int(operands[1].MCID)
                elif o == "EMC":
                    mcid = None
                elif mcid is not None and o in ("Tj", "TJ"):
                    items = [operands[0]] if o == "Tj" else [x for x in operands[0] if isinstance(x, pikepdf.String)]
                    buf.setdefault(mcid, []).extend(bytes(x).decode("latin-1") for x in items)
            texts[page.objgen] = buf

        def walk(e, depth=0):
            if depth > 50:
                return
            k = e.get("/K")
            kids = list(k) if isinstance(k, pikepdf.Array) else [k]
            mc = [int(c) for c in kids if isinstance(c, int)]
            pg = e.get("/Pg")
            if mc and pg is not None:
                words = [w for m in mc for w in texts.get(pg.objgen, {}).get(m, [])]
                joined = (" " if spaced else "").join(w.strip() for w in words if w.strip())
                if joined:
                    e.ActualText = pikepdf.String(joined)
            for c in kids:
                if isinstance(c, pikepdf.Dictionary) and "/S" in c:
                    walk(c, depth + 1)
        walk(pdf.Root.StructTreeRoot)
        pdf.save(dst)
    return dst


def test_actual_text_with_spaces_covers_geometric_word_gaps(docs, tmp_path):
    from pdfeval.runner import evaluate
    base = docs["mut_spaces_as_kerning"]
    assert rule(evaluate(base, use_verapdf=False), "UND-03-D2").status == "fail"
    spaced = evaluate(_with_actual_text(base, tmp_path / "spaced.pdf", True), use_verapdf=False)
    glued = evaluate(_with_actual_text(base, tmp_path / "glued.pdf", False), use_verapdf=False)
    r = rule(spaced, "UND-03-D2")
    assert r.status == "pass", [f.message for f in r.findings]
    assert "durch ActualText mit Leerzeichen" in r.findings[0].message
    assert rule(glued, "UND-03-D2").status == "fail"      # ActualText without spaces does not help


def test_formula_alt_covers_but_paragraph_without_replacement_does_not():
    from types import SimpleNamespace as NS
    from pdfeval.checks.text import _replacement_owner
    elems = [NS(parent=None, role="P", raw_role="P", alt=None, actual_text=None),
             NS(parent=0, role="Formula", raw_role="Formula", alt="E equals m c squared", actual_text=None),
             NS(parent=0, role="Span", raw_role="Span", alt="ignored on a Span", actual_text=None),
             NS(parent=0, role="Span", raw_role="Span", alt=None, actual_text="glued")]
    ctx = NS(facts=NS(elems=elems), elem_of_mcid=lambda page, m: m, role=lambda e: e.role or e.raw_role)
    assert _replacement_owner(ctx, 0, 1) == 1          # Formula with /Alt
    assert _replacement_owner(ctx, 0, 2) is None       # /Alt only counts on Formula/Figure
    assert _replacement_owner(ctx, 0, 3) is None       # ActualText without a space does not help
    assert _replacement_owner(ctx, 0, 0) is None
