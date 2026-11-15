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


def _text_pdf(path, gray: float, dx: float = 0.0):
    import pikepdf
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    lines = " ".join(f"BT /F1 14 Tf {gray} g {72 + dx} {760 - 18 * k} Td (Pale text line number {k} of a long block "
                     f"that fills the page.) Tj ET" for k in range(30))
    pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                     Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                                                     Contents=pdf.make_stream(lines.encode()))))
    pdf.save(path)
    return path


def test_integrity_ignores_colour_only_changes(tmp_path):
    """ADR-0012: recolouring text in place (contrast repair) is no integrity change; moving it is."""
    from pdfeval.catalog import load_scoring
    from pdfeval.facts import extract
    from pdfeval.integrity import check_integrity
    cfg = dict(load_scoring().integrity)
    orig = extract(_text_pdf(tmp_path / "o.pdf", 0.8))
    darker = check_integrity(orig, extract(_text_pdf(tmp_path / "d.pdf", 0.35)), cfg)
    page = darker["pages"][0]
    assert page["changed_pixel_ratio"] > cfg["max_changed_pixel_ratio"]  # many pixels changed ...
    assert darker["status"] == "passed" and page["colour_only_ratio"] > page["shape_change_ratio"]  # ... colour only
    moved = check_integrity(orig, extract(_text_pdf(tmp_path / "m.pdf", 0.8, dx=6)), cfg)
    assert moved["status"] == "integrity_failed"
    strict = check_integrity(orig, extract(_text_pdf(tmp_path / "d2.pdf", 0.35)), {**cfg, "ignore_colour_only_changes": False})
    assert strict["status"] == "integrity_failed"


def test_terminal_summary_is_plain_language(evaluated):
    """`pdfeval evaluate` ohne --details: Ergebnis, Bedeutung, Befunde nach Belegklasse, kein Fachjargon."""
    import json as _json
    from pdfeval.report.summary import STATUS, batch_line, summary_lines
    rep = _json.loads(evaluated("mut_alt_removed").model_dump_json())
    text = "\n".join(summary_lines(rep, {"html": "x.report.html"}, "mut.pdf"))
    head = STATUS[rep["headline_status"]][0]
    assert f"Ergebnis:     {head}" in text and "Bericht:      x.report.html" in text
    assert "Q nicht berechenbar" in text and "KI-Bewertung: nicht ausgeführt" in text  # ohne Modell
    assert "Fehler:" in text and "(PER-01" in text and "keine PDF/UA- oder WCAG-Zertifizierung" in text
    assert "Coverage" not in text and "q_status" not in text
    assert batch_line(rep, "mut.pdf").startswith("mut.pdf")
