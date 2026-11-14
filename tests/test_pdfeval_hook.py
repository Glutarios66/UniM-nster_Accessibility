"""D40: the deterministic part of pdfeval runs after every pdfa11y run, without GenAI."""

from __future__ import annotations

import json
import sys

import pytest

from pdfa11y.infrastructure.settings import reset_settings_cache

FAKE = r'''
import json, os, sys, pathlib
args = sys.argv[1:]
assert args[0] == "evaluate"
pdf = pathlib.Path(args[1]); out = pathlib.Path(args[args.index("-o") + 1])
seen = {k: v for k, v in os.environ.items() if k.startswith("PDFEVAL_")}
rep = {"report_schema_version": "x", "scores": {"T": 0.9, "S": None, "Q": None, "q_status": "not_computable"},
       "conformance_status": "baseline_not_met", "headline_status": "baseline_not_met", "integrity": {"status": "passed"},
       "requirements": [{"id": "PER-01", "status": "pass"}, {"id": "PER-04", "status": "fail"}],
       "validator": {"failed_rules": [["ua1", "r", "t", "PER-04"]]},
       "_argv": args, "_env": seen, "_cwd": os.getcwd()}
(out / f"{pdf.stem}.report.json").write_text(json.dumps(rep))
(out / f"{pdf.stem}.report.html").write_text("<html></html>")
'''


@pytest.fixture()
def fake_pdfeval(tmp_path, monkeypatch):
    script = tmp_path / "fake_pdfeval.py"
    script.write_text(FAKE)
    monkeypatch.setenv("PDFA11Y_PDFEVAL", "on")
    monkeypatch.setenv("PDFA11Y_PDFEVAL_CMD", f"{sys.executable} {script}")
    monkeypatch.setenv("PDFEVAL_PROVIDER", "unigpt")  # must not reach pdfeval
    monkeypatch.setenv("PDFEVAL_MODEL", "DeepSeek-V4-Flash")
    reset_settings_cache()
    yield
    reset_settings_cache()


def test_pdfeval_runs_after_every_run_without_genai(fixtures_dir, fake_pdfeval, svc):
    src = fixtures_dir / "pilot" / "german.pdf"
    rs = svc.process_file(src, "baseline", {"no_cache": True})
    pe = rs.metrics["pdfeval"]
    assert pe["ran"] and pe["T"] == 0.9 and pe["integrity"] == "passed" and pe["failing"] == ["PER-04"]
    assert pe["requirements"] == {"pass": 1, "fail": 1} and pe["validator_failed_rules"] == 1
    run = svc.get_run(rs.run_id)
    art = {a["kind"] if isinstance(a, dict) else a for a in run["artifacts"]}
    assert {"pdfeval_report", "pdfeval_report_html"} <= art
    rep = json.loads((rs.run_dir / "pdfeval" / "output.report.json").read_text())
    assert "--provider" not in rep["_argv"] and "--original" in rep["_argv"]
    assert rep["_env"] == {}  # every PDFEVAL_* provider variable removed
    assert rep["_cwd"].endswith("pdfeval")  # no project .env above the report folder
    ex = json.loads((rs.run_dir / "execution_report.json").read_text())
    assert ex["independent_evaluation"]["T"] == 0.9
    row = svc.compare_runs([rs.run_id])[0]
    assert row["pdfeval_T"] == 0.9 and row["pdfeval_status"] == "baseline_not_met"


def test_pdfeval_off_and_option(fixtures_dir, fake_pdfeval, svc, monkeypatch):
    src = fixtures_dir / "pilot" / "german.pdf"
    rs = svc.process_file(src, "baseline", {"no_cache": True, "pdfeval": False})
    assert rs.metrics["pdfeval"]["ran"] is False and "disabled" in rs.metrics["pdfeval"]["reason"]
    monkeypatch.setenv("PDFA11Y_PDFEVAL_CMD", "/nonexistent/pdfeval")
    reset_settings_cache()
    rs = svc.process_file(src, "baseline", {"no_cache": True})
    assert rs.status in ("succeeded", "partial") and rs.metrics["pdfeval"]["ran"] is False  # never fails the run


def test_real_pdfeval_deterministic(fixtures_dir, monkeypatch):
    from pdfa11y.adapters.validation.pdfeval_runner import command
    from pdfa11y.application.services import Service
    monkeypatch.delenv("PDFA11Y_PDFEVAL_CMD", raising=False)
    if command() is None:
        pytest.skip("pdfeval not installed (pdfeval/.venv)")
    monkeypatch.setenv("PDFA11Y_PDFEVAL", "on")
    reset_settings_cache()
    rs = Service().process_file(fixtures_dir / "pilot" / "german.pdf", "baseline", {"no_cache": True})
    pe = rs.metrics["pdfeval"]
    reset_settings_cache()
    assert pe["ran"], pe
    assert 0.0 <= pe["T"] <= 1.0 and pe["S"] is None and pe["integrity"] == "passed"
