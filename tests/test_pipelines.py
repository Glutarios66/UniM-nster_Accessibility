"""Pipeline configuration, routing, unavailability reporting, OCR, validators, exceptions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import requires_tesseract, requires_verapdf
from pdfa11y.pipeline.config import PipelineConfig, load_pipeline
from pdfa11y.pipeline.registry import validate_pipeline


def test_builtin_pipelines_are_valid():
    for name in ("baseline", "hybrid", "image_first", "preserve", "auto", "fix_metadata", "evaluate"):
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
    assert two.route["rule"] == "R2b.complex_without_genai" and two.route["fallback_from"] == "hybrid"
    simple = svc.process_file(fixtures_dir / "pilot" / "german.pdf", "auto")
    assert simple.route["rule"] == "R4.default_deterministic"
    man = json.loads((simple.run_dir / "manifest.json").read_text())
    assert any(d["stage"] == "route" for d in man["decisions"])


def test_two_strategies_distinguishable(fixtures_dir, svc):
    a = svc.process_file(fixtures_dir / "pilot" / "tagged_partial.pdf", "preserve")
    b = svc.process_file(fixtures_dir / "pilot" / "tagged_partial.pdf", "baseline")
    ra, rb = svc.get_run(a.run_id), svc.get_run(b.run_id)
    sa = {s["stage"]: s["adapter"] for s in ra["stages"]}
    sb = {s["stage"]: s["adapter"] for s in rb["stages"]}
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
def test_verapdf_results_and_evidence_gated_claim(fixtures_dir, svc):
    good = svc.process_file(fixtures_dir / "pilot" / "report_figure.pdf", "baseline")
    assert good.metrics["verapdf_ran"] and good.metrics["verapdf_compliant"] is True
    assert good.metrics["conformance_claimed"] is True
    bad = svc.process_file(fixtures_dir / "pilot" / "nonembedded_fonts.pdf", "baseline")
    assert bad.metrics["conformance_claimed"] is False
    rep = json.loads((bad.run_dir / "evaluation_report.json").read_text())
    assert any(c["check_id"].startswith("V-7.21.4.1") for c in rep["checks"])
    import pikepdf
    with pikepdf.open(bad.output_pdf) as pdf:
        assert pdf.open_metadata().get("pdfuaid:part") is None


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


def test_fix_metadata_only(fixtures_dir, svc):
    rs = svc.process_file(fixtures_dir / "pilot" / "german.pdf", "fix_metadata")
    import pikepdf
    with pikepdf.open(rs.output_pdf) as pdf:
        assert str(pdf.Root.Lang) == "de"
        assert "/StructTreeRoot" not in pdf.Root  # structure untouched
        assert pdf.Root.ViewerPreferences.DisplayDocTitle
