"""Determinismus, Integrität, Berichtsausgabe, Mutations-Erkennung und Monotonie, Übereinstimmungsmetriken."""

from __future__ import annotations

import json
import shutil

import pikepdf

from pdfeval.report.model import Report
from pdfeval.report.render import compare_reports, to_html
from pdfeval.runner import evaluate
from pdfeval.validation.agreement import spearman, weighted_kappa
from pdfeval.validation.mutations import run_suite


def test_deterministic_reproducible(docs):
    a = evaluate(docs["good"], verapdf_profiles=("ua2",))
    b = evaluate(docs["good"], verapdf_profiles=("ua2",))
    assert a.deterministic_digest == b.deterministic_digest
    strip = lambda r: {k: v for k, v in json.loads(r.model_dump_json()).items() if k not in ("generated_at", "methodology")}
    assert strip(a) == strip(b)


def test_report_without_key_is_valid_and_has_no_q(evaluated):
    rep = evaluated("good")
    data = json.loads(rep.model_dump_json())
    Report.model_validate(data)
    assert data["scores"]["Q"] is None and data["scores"]["T"] is not None
    assert data["semantic"]["status"] == "untested_no_model"
    html = to_html(data)
    ids = [q["id"] for q in data["requirements"]]
    assert len(ids) == 43 and all(f'id="{i}"' in html for i in ids)
    assert '<html lang="de">' in html and "keine PDF/UA- oder WCAG-Zertifizierung" in html.replace("KEINE", "keine")


def test_integrity(docs, tmp_path):
    same = tmp_path / "copy.pdf"
    shutil.copyfile(docs["good"], same)
    ok = evaluate(same, docs["good"], use_verapdf=False)
    assert ok.integrity["status"] == "passed"
    broken = tmp_path / "broken.pdf"
    with pikepdf.open(docs["good"]) as pdf:
        page = pdf.pages[0]
        ops = [op for op in pikepdf.parse_content_stream(page) if str(op.operator) != "Tj"][:]  # remove all text
        page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(ops))
        pdf.save(broken)
    bad = evaluate(broken, docs["good"], use_verapdf=False)
    assert bad.integrity["status"] == "integrity_failed" and bad.headline_status == "integrity_failed"
    assert bad.integrity["text"]["missing"] > 50


def test_compare_before_after(evaluated):
    before = json.loads(evaluated("untagged").model_dump_json())
    after = json.loads(evaluated("good").model_dump_json())
    cmp = compare_reports(before, after)
    assert "PER-06" in cmp["improved"] and cmp["scores"]["T"]["delta"] > 0


def test_mutations_detected_and_monotonic(docs, tmp_path):
    rows = run_suite([docs["good"]], tmp_path, use_verapdf=False)
    ok = [r for r in rows if r["status"] == "ok"]
    assert len(ok) >= 20
    undetected = [r["mutation"] for r in ok if not r["detected"]]
    non_mono = [r["mutation"] for r in ok if not r["monotonic"]]
    assert not undetected, undetected
    assert not non_mono, non_mono


def test_agreement_metrics_math():
    assert spearman([1, 2, 3, 4], [1, 2, 3, 4]) == 1.0
    assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == -1.0
    assert weighted_kappa([0, 1, 2, 3, 4], [0, 1, 2, 3, 4]) == 1.0
    assert weighted_kappa([0, 0, 4, 4], [4, 4, 0, 0]) < 0
