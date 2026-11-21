"""Formula recognition (adapters/enrich/formulas.py, latex_speech.py) - external tools and the VLM are faked."""

from __future__ import annotations

import pytest

from pdfa11y.adapters.enrich import formulas as F
from pdfa11y.adapters.enrich.latex_speech import latex_to_speech
from pdfa11y.ir.models import Role


@pytest.fixture(autouse=True)
def paddle_switched_on(monkeypatch):
    """The tests stub the runner; conftest switches the real tool off."""
    monkeypatch.setenv("PDFA11Y_PADDLE_CMD", "stubbed")


@pytest.mark.parametrize("latex,en,de", [
    (r"E = mc^2", "E equals m c squared", "E gleich m c zum Quadrat"),
    (r"\int_0^\pi \sin(x)\,dx = 2", "the integral from 0 to pi of sine of x d x equals 2",
     "das Integral von 0 bis pi über Sinus von x d x gleich 2"),
    (r"\det(A) = ad - bc", "determinant of A equals a d minus b c", "Determinante von A gleich a d minus b c"),
    (r"\frac{a}{b}", "a over b", "a durch b"),
    (r"\sqrt{x^{3}}", "the square root of x cubed", "Wurzel aus x hoch drei"),
])

def test_latex_speech(latex, en, de):
    assert latex_to_speech(latex, "en") == en and latex_to_speech(latex, "de-DE") == de


def test_cross_check_normalisation_and_json_repair():
    assert F.norm_latex(r"\int\limits_{0}^{\pi}\sin(x)d x=2") == F.norm_latex(r"\int_0^\pi \sin(x)\,dx = 2")
    assert F.norm_latex(r"\mathsf{d e t}(A)=\mathsf{a}d-b c") == F.norm_latex(r"\det(A) = ad - bc")
    assert F.norm_latex(r"\sum_{j=1}^{n} j") != F.norm_latex(r"\sum_{i=1}^{n} i")  # renamed variable is a disagreement
    assert F.fix_json_escapes("\x0crac{a}{b} + \text{x}") == r"\frac{a}{b} + \text{x}"
    assert F._trim(r": x^2+y^2=z^2,") == "x^2+y^2=z^2"
    assert F.to_mathml(r"E=mc^2").startswith("<math")


def _ir_with_figure(fixtures_dir, tmp_path):
    from pdfa11y.infrastructure.settings import get_settings
    from pdfa11y.pipeline.context import StageContext
    from pdfa11y.pipeline.registry import get_adapter
    ctx = StageContext(run_id="t", work_dir=tmp_path, source_pdf=fixtures_dir / "pilot" / "report_figure.pdf",
                       settings=get_settings())
    ir = None
    for name in ("pikepdf_parser", "pdfminer_grounded", "rule_based"):
        a = get_adapter(name)
        ir = a.run(ir, ctx, a.parse_params({})).ir
    fig = next(e for e in ir.elements.values() if e.role == Role.FIGURE)
    return ir, ctx, fig


def test_figure_becomes_formula_with_local_recogniser(fixtures_dir, tmp_path, monkeypatch):
    ir, ctx, fig = _ir_with_figure(fixtures_dir, tmp_path)
    monkeypatch.setattr(F.FormulaRecognition, "_detect", lambda self, ir, ctx, p: {fig.pages[0]: [(fig.bbox, 0.9)]})
    monkeypatch.setattr(F.FormulaRecognition, "_pp_formulanet", lambda self, ctx, items, p: {k: r"E=m c^{2}" for k in items})
    a = F.FormulaRecognition()
    res = a.run(ir, ctx, a.parse_params({"recognizer": "pp_formulanet", "cross_check": False, "speech": "rules"}))
    assert res.counts["formulas"] == 1 and fig.role == Role.FORMULA
    assert fig.alt == "E equals m c squared" and fig.attributes["mathml"].startswith("<math")
    assert fig.needs_review and fig.attributes["formula_source"] == "pp_formulanet"


def test_vlm_and_local_disagreement_is_flagged(fixtures_dir, tmp_path, monkeypatch):
    ir, ctx, fig = _ir_with_figure(fixtures_dir, tmp_path)
    monkeypatch.setattr(F.FormulaRecognition, "_detect", lambda self, ir, ctx, p: {fig.pages[0]: [(fig.bbox, 0.9)]})
    monkeypatch.setattr(F.FormulaRecognition, "_pp_formulanet",
                        lambda self, ctx, items, p: {k: r"\sum_{j=1}^{n} j" for k in items})
    monkeypatch.setattr(F.FormulaRecognition, "_vlm", lambda self, ir, ctx, items, p, c: {
        k: F._VlmOut(is_formula=True, latex=r"\sum_{i=1}^{n} i", spoken="the sum of i from 1 to n", confidence=0.9)
        for k in items})
    a = F.FormulaRecognition()
    res = a.run(ir, ctx, a.parse_params({}))
    assert res.counts["disagree"] == 1 and fig.role == Role.FORMULA and fig.needs_review
    assert fig.alt == "the sum of i from 1 to n" and fig.attributes["latex"] == r"\sum_{i=1}^{n} i"
    assert any(i.code == "enrich.formula_disagreement" for i in ir.issues)


def test_crashing_optional_step_is_skipped_and_rolled_back(fixtures_dir, svc, monkeypatch):
    """An optional step that raises (e.g. an external tool that does not run on this machine) must not fail the run
    and must not leave a half-changed IR behind."""
    def boom(self, ir, ctx, params):
        next(iter(ir.elements.values())).attributes["half_done"] = True  # partial change before the crash
        raise RuntimeError("paddle_runner.py failed (rc=1): simulated")
    monkeypatch.setattr(F.FormulaRecognition, "_detect", boom)
    rs = svc.process_file(fixtures_dir / "pilot" / "report_figure.pdf", "formulas", {"no_cache": True})
    assert rs.status == "partial"
    run = svc.get_run(rs.run_id)
    assert [st["status"] for st in run["stages"] if st["adapter"] == "formula_recognition"] == ["failed"]
    from pdfa11y.ir.io import load_ir
    ir = load_ir(svc.artifact_path(rs.run_id, "ir"))
    assert not any(e.attributes.get("half_done") for e in ir.elements.values())
    assert any(i.code == "enrich.optional_failed" for i in ir.issues)


def test_formula_detection_only_on_candidate_pages(fixtures_dir, tmp_path, monkeypatch):
    """D45: PP-DocLayout runs only on pages with a Figure, a math font or a non-ASCII math character."""
    from pdfa11y.infrastructure.settings import get_settings
    from pdfa11y.pipeline.context import StageContext
    from pdfa11y.pipeline.registry import get_adapter
    ctx = StageContext(run_id="t", work_dir=tmp_path, source_pdf=fixtures_dir / "pilot" / "two_column.pdf",
                       settings=get_settings())
    ir = None
    for name in ("pikepdf_parser", "pdfminer_grounded", "rule_based"):
        a = get_adapter(name)
        ir = a.run(ir, ctx, a.parse_params({})).ir
    assert len(ir.pages) == 3 and F.formula_candidate_pages(ir) == []
    p0, p1, p2 = (ir.pages[i].spans[0] for i in range(3))
    p0.text = "a = b + c < d"          # ASCII operators alone: ordinary text
    p1.text = "x² ≤ ∑ α"               # superscript, math operators, Greek
    p2.font_name = "ABCDEF+CMMI10"     # TeX math italic
    assert F.formula_candidate_pages(ir) == [1, 2]
    for ch, want in (("∫", True), ("π", True), ("₂", True), ("𝑥", True), ("=", False), ("ä", False), ("•", False)):
        assert F._math_char(ch) is want, ch
    calls = []

    def fake_run(env_name, cmd, script, args, timeout, env=None):
        calls.append(args)
        return {"pages": {}}
    monkeypatch.setattr("pdfa11y.adapters.structure.external._run_isolated", fake_run)
    a = F.FormulaRecognition()
    assert a._detect(ir, ctx, a.parse_params({})) == {}
    assert calls[-1][-1] == "1,2"                      # only the candidate pages go to PP-DocLayout
    a._detect(ir, ctx, a.parse_params({"candidate_pages_only": False}))
    assert len(calls[-1]) == 4                         # previous behaviour: no page list, all pages
    p1.text, p2.font_name = "plain", "Helvetica"
    calls.clear()
    assert a._detect(ir, ctx, a.parse_params({})) == {} and calls == []   # no candidate page: no Paddle process


def test_d50_photos_and_arrow_only_pages_are_no_candidates(fixtures_dir, tmp_path, monkeypatch):
    """D50: a Figure counts only if its rendered box is mostly white (formula image), and arrows alone do not make a
    page a candidate. With the defaults of formula_candidate_pages (0 / False) the D45 rule is unchanged."""
    ir, ctx, fig = _ir_with_figure(fixtures_dir, tmp_path)
    pg = fig.pages[0]
    for p in ir.pages:  # no math text anywhere, so only the Figure decides
        for s in p.spans:
            s.text, s.font_name = "plain", "Helvetica"
    share = {"value": 0.2}
    monkeypatch.setattr(F, "figure_white_share", lambda pdf, figs, dpi=72: {e.id: share["value"] for e in figs})
    assert F.formula_candidate_pages(ir) == [pg]                                     # D45: every Figure
    assert F.formula_candidate_pages(ir, ctx.working_pdf, 0.5, True) == []           # photo-like: left out
    share["value"] = 0.9
    assert F.formula_candidate_pages(ir, ctx.working_pdf, 0.5, True) == [pg]         # formula-like image: kept
    share["value"] = 0.2
    span = ir.pages[pg].spans[0]
    span.text = "Weiter → Seite 3 ↑"                                                  # arrows only
    assert F.formula_candidate_pages(ir, ctx.working_pdf, 0.5, True) == []
    assert F.formula_candidate_pages(ir, ctx.working_pdf, 0.5, False) == [pg]        # D45 counted arrows
    span.text = "x → ∞, α ≤ 1"                                                        # arrows next to real math
    assert F.formula_candidate_pages(ir, ctx.working_pdf, 0.5, True) == [pg]
    a = F.FormulaRecognition()
    assert a.parse_params({}).photo_white_min == 0.5 and a.parse_params({}).skip_arrow_only is True


def test_d50_white_share_is_measured_on_the_rendered_figure(fixtures_dir, tmp_path):
    ir, ctx, fig = _ir_with_figure(fixtures_dir, tmp_path)
    share = F.figure_white_share(ctx.working_pdf, [fig])
    assert set(share) == {fig.id} and 0.0 <= share[fig.id] <= 1.0
    assert F.figure_white_share(tmp_path / "missing.pdf", [fig]) == {fig.id: 1.0}     # not renderable: kept


def test_figure_outside_the_page_does_not_break_formulas_or_alt_text(fixtures_dir, tmp_path):
    """A Figure drawn completely outside the visible page (seen 2026-11-20: x from -419 to -93 pt) made both the D50
    white-share filter and the alt-text crop fail with an inverted crop box. Now the formula filter keeps the Figure
    (D45 rule) and the alt-text stage skips it with a warning; no AI call is made for it."""
    from pdfa11y.adapters.ai.gateway import AIGateway
    from pdfa11y.adapters.ai.render import crop_png, render_page_png, visible_on_page
    from pdfa11y.adapters.ai.stage_adapters import GenAIAltText
    from pdfa11y.ir.models import BBox
    ir, ctx, fig = _ir_with_figure(fixtures_dir, tmp_path)
    fig.bbox = BBox(x0=-418.96, y0=387.95, x1=-92.57, y1=494.82)
    fig.alt, fig.attributes = None, {}
    assert F.figure_white_share(ctx.working_pdf, [fig]) == {fig.id: 1.0}
    assert fig.pages[0] in F.formula_candidate_pages(ir, ctx.working_pdf, 0.5, True)
    nb = BBox(x0=-0.8, y0=0.3, x1=-0.2, y1=0.5)
    assert not visible_on_page(nb) and visible_on_page(BBox(x0=-0.1, y0=0.1, x1=0.3, y1=0.4))
    png = render_page_png(ctx.working_pdf, fig.pages[0], max_px=400)[0]
    assert crop_png(png, nb)                                   # clamped, no exception
    ctx.ai = AIGateway(allow_external=False)
    a = GenAIAltText()
    res = a.run(ir, ctx, a.parse_params({}))
    assert res.counts["offpage_skipped"] == 1 and res.counts["alt_set"] == 0 and not ctx.ai.ledger
    assert any(i.code == "enrich.figure_outside_page" and i.element_id == fig.id for i in ir.issues)


def test_d51_inline_formula_takes_operator_glyphs_of_the_same_line(fixtures_dir, tmp_path):
    """D51: operator glyphs whose boxes reach below the detected formula box (wrong font metrics), or that the content
    stream draws after the equation label, belong to the inline formula; the label stays in the paragraph. With
    inline_tolerant false the D24 rule (centre within 1 pt, contiguous run) applies."""
    from pdfa11y.ir.models import BBox, ContentRef, Element, Line, TextSpan
    ir, ctx, fig = _ir_with_figure(fixtures_dir, tmp_path)
    page = ir.pages[0]
    words = [("P", 112, 184, 118, 194, "FSBrabo-Italic"), ("=", 129, 178, 137, 188, "TeXCMMathsSymbols"),
             ("N", 140, 184, 148, 194, "FSBrabo-Italic"), (":", 160, 184, 163, 194, "TeXCMMathsItalic"),
             ("(10)", 405, 184, 424, 194, "FSBrabo-Regular"), ("+", 150, 180, 157, 190, "TeXCMMathsSymbols")]
    spans = []
    for i, (t, x0, y0, x1, y1, font) in enumerate(words):
        s = TextSpan(id=f"tsp{i}", page=0, text=t, bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y1), font_name="AB+" + font,
                     font_size=10, op_index=900 + i, char_start=0, char_end=len(t))
        page.spans.append(s)
        spans.append(s)
    page.lines.append(Line(id="tl0", page=0, span_ids=[s.id for s in spans[:5]], bbox=BBox(x0=112, y0=178, x1=424, y1=194),
                           text="P = N : (10)", font_size=10))
    page.lines.append(Line(id="tl1", page=0, span_ids=["tsp5"], bbox=spans[5].bbox, text="+", font_size=10))
    p = Element(id="tp", role=Role.P, pages=[0], bbox=BBox(x0=112, y0=176, x1=424, y1=194),
                content=[ContentRef(kind="span", ref_id=s.id, page=0) for s in spans], text="P = N : (10) +")
    ir.elements[p.id] = p
    box = BBox(x0=109, y0=185, x1=166, y1=196)
    a = F.FormulaRecognition()
    old = a._match(ir, 0, box, 0.94, a.parse_params({"inline_tolerant": False}), set())
    assert old is None                                             # "=" breaks the run, "+" lies outside: no formula
    child = a._match(ir, 0, box, 0.94, a.parse_params({}), set())
    assert child is not None and child.parent_id == "tp"
    assert [r.ref_id for r in child.content] == ["tsp0", "tsp1", "tsp2", "tsp5", "tsp3"]   # left to right
    assert [r.ref_id for r in p.content] == ["tsp4"]               # only the label "(10)" stays in the paragraph


def test_speech_marks_the_end_of_a_compound_fraction_or_root():
    """D60: "v^2/(2g) + z" must not sound like v^2/(2g + z) (01030000000111, PER-14-S1 = 2 for this formula)."""
    from pdfa11y.adapters.enrich.latex_speech import latex_to_speech
    assert latex_to_speech(r"\frac{v^{2}}{2g}+z=C") == \
        "the fraction with numerator v squared and denominator 2 g, end fraction, plus z equals C"
    assert latex_to_speech(r"\sqrt{x+1}+2", "de") == "Wurzel aus x plus 1, Ende der Wurzel, plus 2"
    assert latex_to_speech(r"\frac{a+b}{c}") == "the fraction with numerator a plus b and denominator c"  # at the end
    assert latex_to_speech(r"v=\frac{k}{r}") == "v equals k over r"                                       # simple form


def test_speech_reads_words_in_style_groups_as_words():
    """D62: \\mathrm{softmax} is read as a word (arxiv_1706.03762), single letters stay letters."""
    from pdfa11y.adapters.enrich.latex_speech import latex_to_speech
    assert latex_to_speech(r"\mathrm{softmax}(x)") == "softmax open paren x close paren"
    assert latex_to_speech(r"\mathbf{x}+\mathrm{d}") == "x plus d"
    assert latex_to_speech(r"\operatorname{det}(A)") == "determinant of A"
