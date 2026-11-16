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
