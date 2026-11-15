"""Plain-language terminal output of pdfa11y (cli_text): what came out, what it means, what is open."""

from __future__ import annotations

from pdfa11y.cli_text import batch_table_lines, mmss, run_summary_lines, verapdf_text


def _run(status="succeeded", **kw):
    base = {"id": "run-x", "status": status, "pipeline": "auto", "duration_s": 75.2, "error": None,
            "route": {"pipeline": "hybrid", "rule": "R2.genai_benefit", "features": {"uncaptioned_figures": 3}},
            "stages": [], "metrics": {"verapdf_ran": True, "verapdf_profile": "ua1", "verapdf_compliant": True,
                                      "verapdf_failed_rules": 0, "conformance_claimed": True,
                                      "pdfeval": {"ran": False, "reason": "disabled (PDFA11Y_PDFEVAL=off or option pdfeval=false)"}}}
    base.update(kw)
    return base


def test_success_summary_is_plain_language():
    ex = {"selected_pipeline": "hybrid", "genai": {"used": True, "calls": 12, "models": ["gemma-4-31B-it"], "credits": 0.0123}}
    text = "\n".join(run_summary_lines(_run(), ex, None, None, "out/a/a.pdf", "a.pdf"))
    assert "fertig – überarbeitete Fassung erstellt (1:15 min)" in text
    assert "PDF/UA-1 erfüllt – 0 verletzte Regeln; PDF/UA-Kennzeichnung gesetzt" in text
    assert "automatisch gewählt" in text and "3 Abbildungen ohne Bildunterschrift" in text
    assert "12 Anfragen an gemma-4-31B-it" in text and "abgeschaltet (PDFA11Y_PDFEVAL=off)" in text
    assert "requirements:" not in text and "experimental" not in text  # technical figures only with --details


def test_failed_and_partial_runs_say_why():
    text = "\n".join(run_summary_lines(_run("failed", error="worker process exited with code -15"), None, None, None, None, "b.pdf"))
    assert "fehlgeschlagen" in text and "code -15" in text and "pdfa11y show run-x" in text
    m = _run("partial")["metrics"] | {"verapdf_compliant": False, "verapdf_failed_rules": 2, "conformance_claimed": False}
    run = _run("partial", metrics=m, stages=[{"stage": "write", "adapter": "pikepdf_struct_writer", "status": "partial"}])
    ev = {"checks": [{"check_id": "V-7.3-1", "title": "Figure tags shall include ...", "status": "fail"},
                     {"check_id": "V-5-1", "title": "The PDF/UA version ...", "status": "fail"}]}
    text = "\n".join(run_summary_lines(run, None, ev, None, None, "c.pdf", {"default_artifact_text_ops": 7}))
    assert "fertig, mit Hinweisen" in text and "7 Textstücke ohne Zuordnung" in text
    assert "1 Regel verletzt" in text and "Abbildung ohne Alternativtext (Regel 7.3)" in text
    assert "Kennzeichnung fehlt" not in text  # the withheld identification is explained, not listed as a defect


def test_pdfeval_result_with_titles():
    pe = {"ran": True, "T": 0.9337, "headline_status": "baseline_not_met", "failing": ["PER-02"]}
    rep = {"requirements": [{"id": "PER-02", "title_de": "Alternativtext", "status": "fail"}]}
    run = _run(metrics=_run()["metrics"] | {"pdfeval": pe})
    text = "\n".join(run_summary_lines(run, None, None, rep, None, "d.pdf"))
    assert "Basisanforderungen nicht erfüllt – technischer Wert T = 0,93" in text and "Alternativtext (PER-02)" in text


def test_verapdf_texts_and_batch_table():
    assert verapdf_text("V-7.21.4.1-1", "x").startswith("Schrift ist nicht eingebettet")
    assert verapdf_text("V-9.9-1", "Some new rule").startswith("Some new rule")
    rows = [{"filename": "a.pdf", "status": "succeeded", "verapdf_failed_rules": 0, "route": "hybrid", "duration_s": 61},
            {"filename": "b.pdf", "status": "failed", "error": "worker process exited with code -15"}]
    text = "\n".join(batch_table_lines(rows, 125))
    assert "1 von 2 Dateien überarbeitet (2:05 min)" in text and "erfüllt" in text and "FEHLGESCHLAGEN: worker process" in text
    assert mmss(59) == "59 s" and mmss(None) == "–"
