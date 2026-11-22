"""Pipeline configuration, routing, unavailability reporting, OCR, validators, exceptions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import requires_tesseract, requires_verapdf
from pdfa11y.pipeline.config import PipelineConfig, load_pipeline
from pdfa11y.pipeline.registry import validate_pipeline


def test_builtin_pipelines_are_valid():
    for name in ("baseline", "hybrid", "figures", "image_first", "preserve", "auto", "fix_metadata", "evaluate"):
        cfg = load_pipeline(name)
        errors = [i for i in validate_pipeline(cfg, check_capabilities=False) if i.level == "error"]
        assert not errors, (name, errors)


@pytest.mark.parametrize("steps,needle", [
    ([{"stage": "parse", "adapter": "nope"}], "unknown adapter"),
    ([{"stage": "parse", "adapter": "rule_based"}], "implements stage"),
    ([{"stage": "parse", "adapter": "pikepdf_parser", "params": {"bogus": 1}}], "invalid params"),
])
def test_invalid_pipelines_rejected(steps, needle):
    cfg = PipelineConfig.model_validate({"name": "x", "steps": steps})
    assert any(needle in i.message for i in validate_pipeline(cfg, check_capabilities=False))


def test_out_of_order_stages_rejected():
    with pytest.raises(Exception, match="out of order"):
        PipelineConfig.model_validate({"name": "x", "steps": [{"stage": "write", "adapter": "pikepdf_struct_writer"},
                                                             {"stage": "parse", "adapter": "pikepdf_parser"}]})


def test_genai_pipelines_report_unavailable_not_success(fixtures_dir, svc):
    """Without configured providers, hybrid / image_first must NOT silently run the baseline."""
    for p in ("hybrid", "image_first"):
        rs = svc.process_file(fixtures_dir / "pilot" / "two_column.pdf", p, {"no_cache": True})
        assert rs.status == "unavailable", (p, rs.status)
        assert rs.output_pdf is None
        run = svc.get_run(rs.run_id)
        assert any(s["status"] == "unavailable" for s in run["stages"])
        assert not any(s["adapter"] == "rule_based" for s in run["stages"])


def test_auto_routes_on_content(fixtures_dir, svc):
    tagged = svc.process_file(fixtures_dir / "pilot" / "tagged_partial.pdf", "auto")
    assert tagged.route["route"] == "preserve" and tagged.route["rule"] == "R1.usable_existing_tags"
    broken = svc.process_file(fixtures_dir / "pilot" / "tagged_broken.pdf", "auto")
    assert broken.route["route"] != "preserve"
    two = svc.process_file(fixtures_dir / "pilot" / "two_column.pdf", "auto")
    assert two.route["rule"] == "R4.default_deterministic"  # columns alone are no reason for GenAI
    figure = svc.process_file(fixtures_dir / "pilot" / "report_figure.pdf", "auto")
    assert figure.route["features"]["uncaptioned_figures"] == 0 or figure.route["rule"].startswith("R2")
    simple = svc.process_file(fixtures_dir / "pilot" / "german.pdf", "auto")
    assert simple.route["rule"] == "R4.default_deterministic"
    man = json.loads((simple.run_dir / "manifest.json").read_text())
    assert any(d["stage"] == "route" for d in man["decisions"])


def test_two_strategies_distinguishable(fixtures_dir, svc):
    a = svc.process_file(fixtures_dir / "pilot" / "tagged_partial.pdf", "preserve")
    b = svc.process_file(fixtures_dir / "pilot" / "tagged_partial.pdf", "baseline")
    ra, rb = svc.get_run(a.run_id), svc.get_run(b.run_id)
    sa, sb = {}, {}  # first adapter of each stage (D72: tableformer_tables follows rule_based in the structure stage)
    for st in ra["stages"]:
        sa.setdefault(st["stage"], st["adapter"])
    for st in rb["stages"]:
        sb.setdefault(st["stage"], st["adapter"])
    assert sa["structure"] == "existing_tags" and sb["structure"] == "rule_based"
    assert a.metrics["experimental_wcag3_inspired_score"] is not None and b.metrics["experimental_wcag3_inspired_score"] is not None
    assert ra["pipeline_hash"] != rb["pipeline_hash"]


@requires_tesseract
def test_scanned_page_gets_ocr_text_layer(fixtures_dir, svc):
    rs = svc.process_file(fixtures_dir / "pilot" / "scanned.pdf", "baseline", {"no_cache": True})
    assert rs.status in ("succeeded", "partial")
    from pdfa11y.devtools.inspect import structure_tree
    info = structure_tree(rs.output_pdf)
    text = json.dumps(info["tree"])
    assert "Audit" in text  # OCR'd words are tagged content
    run = svc.get_run(rs.run_id)
    assert next(s for s in run["stages"] if s["stage"] == "text_recovery")["status"] == "ok"


@requires_verapdf
def test_verapdf_results_and_evidence_gated_claim(fixtures_dir, svc, monkeypatch, tmp_path):
    good = svc.process_file(fixtures_dir / "pilot" / "report_figure.pdf", "baseline")
    assert good.metrics["verapdf_ran"] and good.metrics["verapdf_compliant"] is True
    assert good.metrics["conformance_claimed"] is True
    # without the bundled substitutes (D30) the standard fonts of this fixture cannot be embedded
    monkeypatch.setattr("pdfa11y.adapters.writer.std_fonts.FONT_DIR", tmp_path / "no-fonts")
    bad = svc.process_file(fixtures_dir / "pilot" / "nonembedded_fonts.pdf", "baseline")
    assert bad.metrics["conformance_claimed"] is False
    rep = json.loads((bad.run_dir / "evaluation_report.json").read_text())
    assert any(c["check_id"].startswith("V-7.21.4.1") for c in rep["checks"])
    import pikepdf
    with pikepdf.open(bad.output_pdf) as pdf:
        assert pdf.open_metadata().get("pdfuaid:part") is None


@requires_verapdf
def test_verapdf_reuses_gate_run_only_for_identical_file(fixtures_dir, svc, monkeypatch):
    """E5: the validate stage reuses the conformance gate's veraPDF run only for byte-identical bytes, the same
    profile, veraPDF version and failure limit; otherwise veraPDF runs again."""
    rs = svc.process_file(fixtures_dir / "pilot" / "report_figure.pdf", "baseline")
    run = svc.get_run(rs.run_id)
    vstage = next(s for s in run["stages"] if s["adapter"] == "verapdf")
    assert rs.metrics["conformance_claimed"] is True and "(gate run reused)" in vstage["summary"]
    rep = json.loads((rs.run_dir / "evaluation_report.json").read_text())
    assert rep["methods"]["verapdf"]["reused_from"].startswith("conformance_gate")
    raw = json.loads((rs.run_dir / "verapdf_report.json").read_text())
    assert raw["report"]["jobs"][0]["itemDetails"]["name"] == str(rs.output_pdf)  # not the candidate's path

    from types import SimpleNamespace
    from pdfa11y.adapters.validation import stage_adapters as SA
    calls = []
    real = SA.run_verapdf
    monkeypatch.setattr(SA, "run_verapdf", lambda *a, **k: calls.append(a[0]) or real(*a, **k))
    ctx = SimpleNamespace(output_pdf=rs.output_pdf, working_pdf=rs.output_pdf, settings=svc.settings, shared={},
                          path=lambda n: rs.run_dir / f"t_{n}")
    gate = SA.ConformanceGate()
    v = SA.VeraPDFValidator()
    # the stored output already carries the identification: the gate validates a copy, then the validator reuses it
    gate.run(None, ctx, SA.ConformanceGateParams())
    assert "verapdf_gate_run" in ctx.shared and len(calls) == 1
    res = v.run(None, ctx, SA.VeraPDFParams())
    assert "(gate run reused)" in res.summary and len(calls) == 1
    # a different failure limit, a disabled reuse or a changed file -> fresh veraPDF run
    for params in (SA.VeraPDFParams(max_failures_displayed=5), SA.VeraPDFParams(reuse_gate_run=False)):
        ctx.shared.pop("checks", None)
        assert "(gate run reused)" not in v.run(None, ctx, params).summary
    assert len(calls) == 3
    ctx.shared["verapdf_gate_run"]["sha256"] = "0" * 64
    assert "(gate run reused)" not in v.run(None, ctx, SA.VeraPDFParams()).summary and len(calls) == 4


@requires_verapdf
def test_standard_fonts_become_compliant_with_liberation(fixtures_dir, svc):
    """D30: Helvetica, Helvetica-Bold and Helvetica-Oblique (bullets as WinAnsi code 127) get Liberation Sans."""
    rs = svc.process_file(fixtures_dir / "pilot" / "nonembedded_fonts.pdf", "baseline")
    assert rs.metrics["verapdf_compliant"] is True and rs.metrics["conformance_claimed"] is True
    run = svc.get_run(rs.run_id)
    subs = sorted(d["outcome"] for d in run["decisions"] if d["rule"] == "writer.font.substitute")
    assert subs == ["LiberationSans-Bold", "LiberationSans-Italic", "LiberationSans-Regular"]


def test_missing_validator_reported_as_not_run(fixtures_dir, monkeypatch):
    from pdfa11y.adapters.validation import verapdf as V
    from pdfa11y.application.services import Service
    from pdfa11y.infrastructure.settings import get_settings
    V.discover.cache_clear()
    s = get_settings()
    monkeypatch.setattr(s, "verapdf_bin", "verapdf-definitely-missing")
    try:
        rs = Service(s).process_file(fixtures_dir / "pilot" / "german.pdf", "evaluate")
        rep = json.loads((rs.run_dir / "evaluation_report.json").read_text())
        v0 = next(c for c in rep["checks"] if c["check_id"] == "V00")
        assert v0["status"] == "not_run" and rep["metrics"]["verapdf_ran"] is False
        assert rep["metrics"]["verapdf_compliant"] is None
    finally:
        V.discover.cache_clear()


def test_invalid_inputs(tmp_path, svc):
    from pdfa11y.application.services import InputError
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"not a pdf at all")
    with pytest.raises(InputError):
        svc.ingest(bad)
    trunc = tmp_path / "t.pdf"
    trunc.write_bytes(b"%PDF-1.7\n1 0 obj << >> endobj\n")
    with pytest.raises(InputError):
        svc.ingest(trunc)


def test_cache_reuse_is_labelled(fixtures_dir, svc):
    svc.process_file(fixtures_dir / "pilot" / "german.pdf", "baseline")
    rs = svc.process_file(fixtures_dir / "pilot" / "german.pdf", "baseline")
    stages = svc.get_run(rs.run_id)["stages"]
    assert any(s["cache_hit"] for s in stages if s["stage"] in ("parse", "layout"))
    assert all(not s["cache_hit"] for s in stages if s["stage"] in ("write", "validate"))


def test_batch_and_compare_flow(fixtures_dir, svc):
    from pdfa11y.workers.worker import drain
    docs = [svc.ingest(fixtures_dir / "eval" / n).id for n in ("memo.pdf", "paper.pdf")]
    job, runs = svc.submit("batch", docs, ["baseline"])
    job2, runs2 = svc.submit("compare", docs[:1], ["baseline", "auto", "image_first"])
    drain(svc, concurrency=2)
    assert svc.get_job(job.id)["status"] == "succeeded"
    rows = svc.compare_runs([r.id for r in runs2])
    statuses = {r["pipeline"]: r["status"] for r in rows}
    assert statuses["baseline"] == "succeeded" and statuses["image_first"] == "unavailable"


def test_batch_progress_messages(fixtures_dir, svc, capsys):
    """`pdfa11y batch` reports on stderr which PDF starts and finishes ([start k/n], [done k/n]) and, as a heartbeat,
    the running PDFs; stdout stays free for --json."""
    from pdfa11y.cli import _drain_with_progress, _last_stage
    files = [fixtures_dir / "eval" / n for n in ("memo.pdf", "paper.pdf")]
    docs = [svc.ingest(f).id for f in files]
    job, runs = svc.submit("batch", docs, ["baseline"])
    _drain_with_progress(svc, job.id, {d: f.name for d, f in zip(docs, files)}, concurrency=1, poll_s=0.2, heartbeat_s=0.0)
    out = capsys.readouterr()
    assert out.out == ""
    for k in (1, 2):
        assert f"[Start {k}/2]" in out.err and f"[fertig {k}/2]" in out.err
    assert "memo.pdf" in out.err and "paper.pdf" in out.err and "[2/2 fertig nach" in out.err
    assert ": fertig" in out.err  # plain status words
    assert svc.get_job(job.id)["status"] == "succeeded"
    assert _last_stage(svc, runs[0].id)  # snapshot names, e.g. "ground_truth"
    assert _last_stage(svc, "run-does-not-exist") is None


def test_fix_metadata_only(fixtures_dir, svc):
    rs = svc.process_file(fixtures_dir / "pilot" / "german.pdf", "fix_metadata")
    import pikepdf
    with pikepdf.open(rs.output_pdf) as pdf:
        assert str(pdf.Root.Lang) == "de"
        assert "/StructTreeRoot" not in pdf.Root  # structure untouched
        assert pdf.Root.ViewerPreferences.DisplayDocTitle


def test_auto_is_the_default_pipeline():
    import inspect
    from pdfa11y.application.services import Service
    from pdfa11y import cli
    for fn in (cli.process, cli.batch):
        assert inspect.signature(fn).parameters["pipeline"].default.default == "auto"
    assert inspect.signature(Service.process_file).parameters["pipeline"].default == "auto"


def test_execution_report_auto_and_explicit():
    from pdfa11y.pipeline.execution_report import build_execution_report, render_text
    stage = {"stage": "structure", "adapter": "llm_refine", "status": "ok", "duration_s": 1.0, "params": {}, "fallback_from": None, "error": None, "summary": "x"}
    failed = {**stage, "stage": "enrich", "adapter": "formula_recognition", "status": "failed", "error": "boom"}
    m = {"run_id": "r", "pipeline": "auto", "status": "partial", "source": {"filename": "a.pdf"}, "stages": [stage, failed],
         "route": {"pipeline": "baseline", "rule": "R2b.genai_benefit_without_genai", "reason": "no LLM", "fallback_from": "hybrid",
                   "features": {"pages": 3, "complexity": "complex", "secret_internal": 1}},
         "decisions": [{"stage": "route", "rule": "fallback", "outcome": "baseline", "reason": "preferred unavailable", "fallback": True}],
         "ai": {"totals": {"calls": 2, "unigpt_credits": 0.01}, "roles": {"llm": {"model": "m1"}}, "external_transmission_allowed": True},
         "metrics": {"verapdf_compliant": True}}
    r = build_execution_report(m)
    assert r["requested_pipeline"] == "auto" and r["selected_pipeline"] == "baseline"
    assert r["selection"]["mode"] == "automatic" and r["selection"]["fallback_from"] == "hybrid"
    assert r["document_characteristics"] == {"pages": 3, "complexity": "complex"}
    assert {f["rule"] for f in r["fallbacks"]} == {"fallback", "stage.optional_failed"}
    assert r["genai"]["models"] == ["m1"] and r["genai"]["used"]
    text = "\n".join(render_text(r))
    assert "R2b.genai_benefit_without_genai" in text and "llm_refine" in text
    e = build_execution_report({**m, "pipeline": "baseline", "route": None})
    assert e["selection"]["mode"] == "explicit" and e["document_characteristics"] == {}


def test_crashing_adapter_uses_its_fallback(fixtures_dir, svc, monkeypatch):
    from pdfa11y.adapters.ocr.tesseract import TesseractOCR
    from pdfa11y.pipeline.config import PipelineConfig

    def boom(self, ir, ctx, params):
        raise RuntimeError("tool crashed")
    monkeypatch.setattr(TesseractOCR, "run", boom)
    cfg = PipelineConfig.model_validate({"name": "t", "steps": [
        {"stage": "parse", "adapter": "pikepdf_parser"},
        {"stage": "text_recovery", "adapter": "tesseract_ocr", "when": "needs_ocr", "fallback": ["none"]},
        {"stage": "layout", "adapter": "pdfminer_grounded"}, {"stage": "structure", "adapter": "rule_based"},
        {"stage": "enrich", "adapter": "rule_semantics"}, {"stage": "write", "adapter": "pikepdf_struct_writer"}]})
    import yaml
    p = svc.settings.home / "crash.yaml"
    p.write_text(yaml.safe_dump(cfg.model_dump(mode="json", exclude_none=True)))
    r = svc.process_file(fixtures_dir / "pilot" / "scanned.pdf", str(p))
    assert r.status != "failed"
    man = json.loads((r.run_dir / "manifest.json").read_text())
    assert any(d["rule"] == "adapter_crashed" for d in man["decisions"])


def test_captions_are_paired_nearest_first():
    """A caption-like line above a figure must not take the figure from the real caption directly below it and push
    that caption onto the next object (GPT.pdf p. 5: chart and decorative dot strip, 2026-11-16)."""
    from types import SimpleNamespace
    from pdfa11y.adapters.structure.rule_based import _Analyzer
    from pdfa11y.ir.models import BBox
    an = SimpleNamespace(body_size=10.0)
    cap = lambda y0, y1, text: SimpleNamespace(kind="caption", text=text, bbox=BBox(x0=50, y0=y0, x1=500, y1=y1), evidence=[])
    above = cap(409, 422, "Figure 2. Example detection coverage")          # 29 pt above the chart
    below = cap(184, 206, "Figure 2. Illustrative bar chart ...")          # 8 pt below the chart
    chart = {"bbox": BBox(x0=50, y0=214, x1=545, y1=380), "caption": None}
    dots = {"bbox": BBox(x0=52, y0=151, x1=498, y1=157), "caption": None}  # 27 pt below the real caption
    _Analyzer.associate_captions(an, {4: [above, below]}, {4: [chart, dots]}, {})
    assert chart["caption"] is below and dots["caption"] is None
    assert [e.value for e in below.evidence if e.kind == "caption_distance"] == [8.0] and not above.evidence
    # without competition the result is as before: the nearest object within 4 x body size
    lone = cap(184, 206, "Figure 3. Something")
    fig = {"bbox": BBox(x0=50, y0=214, x1=545, y1=380), "caption": None}
    far = {"bbox": BBox(x0=50, y0=0, x1=545, y1=100), "caption": None}
    _Analyzer.associate_captions(an, {0: [lone]}, {0: [far, fig]}, {})
    assert fig["caption"] is lone and far["caption"] is None


def _ln(text, x0, y0, x1, size=10.0, bold=0.0):
    from types import SimpleNamespace
    from pdfa11y.ir.models import BBox
    return SimpleNamespace(text=text, bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y0 + size), font_size=size, bold_ratio=bold)


def test_multiline_display_titles_stay_one_block():
    """2026-11-16: bold or large title lines with wide leading continue the block; numbered headings and labels do not."""
    from types import SimpleNamespace
    from pdfa11y.adapters.structure.rule_based import _Analyzer
    an = SimpleNamespace(body_size=11.0)
    gap = lambda a, b: _Analyzer._max_line_gap(an, a, b)
    title1, title2 = _ln("Geschäftsordnung der Findungskommission", 192, 757, 404, 11, 1.0), _ln("der Universität Münster", 241, 736, 355, 11, 1.0)
    assert gap(title1, title2) == 1.0                                               # bold title, gap 0.92 x size
    assert gap(_ln("> Willkommen an der", 10, 415, 190, 20), _ln("Universität Münster", 23, 382, 194, 20)) == 1.0  # 20 pt
    assert gap(title1, _ln("§ 2 Aufgabe", 71, 700, 200, 11, 1.0)) == 0.45                # a numbered heading starts anew
    assert gap(_ln("14 Professuren", 126, 259, 195, 11, 1.0), _ln("Besonderheit:", 112, 235, 197, 11, 1.0)) == 0.45
    assert gap(_ln("normal body text line", 71, 600, 500), _ln("next body line", 71, 585, 500)) == 0.45


def test_wrapped_marker_lines_and_isolated_enumerations():
    """2026-11-16: "... in diesem Jahr zum" / "200. Mal. Am ..." continues the paragraph; inside a list a marker starts
    the next item; a lone "23. Juni 2026" is text, a list continued on the next page ("3." -> "4.") is not."""
    from types import SimpleNamespace
    from pdfa11y.adapters.structure.rule_based import Block, _Analyzer
    wrap = _Analyzer._wrapped_marker_line
    an = SimpleNamespace()
    para = [_ln("Raum, Geometrie, Zahlen und Naturgesetzen. Sein Geburtstag jährt sich in diesem Jahr zum", 50, 600, 300)]
    assert wrap(an, para, _ln("200. Mal. Am 18. November gibt es Gelegenheit", 50, 588, 298))
    assert not wrap(an, [_ln("Die folgenden Schritte sind auszuführen und zu prüfen:", 50, 600, 300)], _ln("1. Erster Schritt", 50, 588, 200))
    assert not wrap(an, [_ln("1. Erster Schritt der Liste mit einem längeren Text", 50, 600, 300)], _ln("2. Zweiter Schritt", 50, 588, 200))
    assert not wrap(an, para, _ln("1. eingerückter Punkt", 70, 588, 200))           # indented: a real item
    real = SimpleNamespace(marker_x=50.0)

    def item(marker, x, text="x"):
        b = Block(lines=[_ln(text, x, 100, 300)], kind="list_item")
        b.marker, b.marker_x = marker, x
        return b
    lone, dash = item("23.", 50), item("*", 50)
    p2 = [item("1.", 62), item("2.", 62), item("3.", 62)]
    cont = item("4.", 50)
    bullet = item("•", 50)
    blocks = {0: [lone, dash, bullet], 1: p2, 2: [cont]}
    _Analyzer._isolated_enumerations(SimpleNamespace(_marker_class=_Analyzer._marker_class, _marker_value=_Analyzer._marker_value), blocks)
    assert lone.kind == "p" and dash.kind == "p" and bullet.kind == "list_item"
    assert all(b.kind == "list_item" for b in p2) and cont.kind == "list_item"
    _ = real


def test_rerun_after_ocr_continues_on_the_ocr_pdf(svc, fixtures_dir):
    """L-OPS-16: a rerun from a snapshot after OCR must write into the PDF with the OCR text layer, not the source."""
    import json
    first = svc.process_file(fixtures_dir / "pilot" / "scanned.pdf", "baseline", {"no_cache": True, "pdfeval": False})
    snap = sorted((first.run_dir / "snapshots").glob("*_layout_*.json"))[0]
    wp = json.loads(snap.read_text())["stage_state"]["working_pdf"]
    assert wp.endswith("working_ocr.pdf"), wp
    run = svc.rerun(first.run_id, "layout")
    second = svc.execute_run(run.id)
    rec = svc.get_run(run.id)
    writer = next(s for s in rec["stages"] if s["stage"] == "write" and s["adapter"] == "pikepdf_struct_writer")
    assert writer["status"] == "ok", writer
    assert second.output_pdf and second.output_pdf.exists()


def test_larger_headings_than_the_first_keep_their_order(tmp_path, svc):
    """2026-11-18 (GPT.pdf p. 13): styles larger than the first heading's all became H1. In a run of consecutive
    headings, a clearly smaller one of these styles is now the larger one's subheading; with text in between (separate
    stories on a front page) both stay H1."""
    import json
    import pikepdf
    from pathlib import Path
    from pdfa11y.adapters.structure import rule_based
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    body = lambda y: "".join(f"BT /F1 10 Tf 72 {y - 14 * i} Td (This is ordinary body text of the page, line {i}.) Tj ET "
                             for i in range(6))
    pages = [f"BT /F1 16 Tf 72 760 Td (Overview) Tj ET {body(730)}",
             f"BT /F1 32 Tf 72 760 Td (SCANNED PAGE) Tj ET BT /F1 22 Tf 72 715 Td (Research note) Tj ET {body(680)}",
             f"BT /F1 34 Tf 72 760 Td (First story) Tj ET {body(720)} BT /F1 30 Tf 72 560 Td (Second story) Tj ET "
             f"{body(520)}"]
    for c in pages:
        pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                         Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                                                         Contents=pdf.make_stream(c.encode()))))
    src = tmp_path / "headings.pdf"
    pdf.save(src)

    def roles():
        rs = svc.process_file(src, "baseline", {"no_cache": True})
        assert rs.status in ("succeeded", "partial"), rs.error
        ir = json.loads(Path(rs.run_dir, "ir.json").read_text())
        return {e["text"]: e["role"] for e in ir["elements"].values() if (e.get("role") or "").startswith("H")}
    got = roles()
    assert got["Overview"] == "H1" and got["SCANNED PAGE"] == "H1" and got["Research note"] == "H2"
    assert got["First story"] == "H1" and got["Second story"] == "H1"
    old = rule_based._Analyzer.SUBHEADING_FIX
    try:
        rule_based._Analyzer.SUBHEADING_FIX = False
        assert roles()["Research note"] == "H1"  # the behaviour before 2026-11-18
    finally:
        rule_based._Analyzer.SUBHEADING_FIX = old
