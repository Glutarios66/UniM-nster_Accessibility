"""Je automatisierbarer Regel mindestens ein Pass- und ein Fail-Fall, wo sinnvoll ein N/A-Fall."""

from __future__ import annotations

import pytest

from conftest import rule

# rule_id: (pass_doc, fail_doc, na_doc)   None = Fall nicht konstruierbar (begründet in docs/validation/rule-fixtures.md)
CASES = {
    "PER-01-D1": ("good", "mut_alt_removed", "minimal"),
    "PER-03-D1": ("good", "mut_artifact_untagged", None),
    "PER-03-D2": ("good", "mut_content_as_artifact", "untagged"),
    "PER-04-D1": ("good", "mut_caption_misplaced", "minimal"),
    "PER-04-D2": ("good", "untagged", "minimal"),
    "PER-05-D1": (None, "defects", "good"),
    "PER-06-D1": ("good", "untagged", None),
    "PER-06-D2": ("good", "mut_roles_nonstandard", "untagged"),
    "PER-06-D3": ("good", "mut_parenttree_broken", "untagged"),
    "PER-06-D4": ("good", "mut_empty_element", "untagged"),
    "PER-07-D1": ("tagged_report", None, "minimal"),
    "PER-08-D1": ("good", "mut_heading_skip", "untagged"),
    "PER-08-D2": ("good", "untagged", None),
    "PER-09-D1": ("good", "defects", "untagged"),
    "PER-09-D2": ("good", "mut_tree_reversed", "untagged"),
    "PER-10-D1": ("good", "mut_empty_element", "untagged"),
    "PER-11-D1": ("good", "mut_listnumbering_removed", "minimal"),
    "PER-11-D2": ("good", "untagged", "minimal"),
    "PER-12-D1": (None, None, "good"),
    "PER-13-D1": ("good", None, "minimal"),
    "PER-13-D2": ("good", "mut_th_to_td", "minimal"),
    "PER-14-D1": (None, None, "good"),
    "PER-14-D2": (None, None, "good"),
    "PER-16-D1": ("good", None, None),
    "PER-16-D2": ("good", "defects", "minimal"),
    "PER-17-D1": ("good", None, "minimal"),
    "PER-18-D1": ("good", "various", None),
    "PER-18-D2": (None, None, "good"),
    "PER-19-D1": ("good", "mut_unicode_destroyed", None),
    "PER-19-D2": ("scanned_ocr", "scanned", "good"),
    "PER-19-D3": ("good", "mut_unicode_destroyed", "scanned"),
    "PER-20-D1": ("good", "untagged", "scanned"),
    "PER-21-D1": ("various", "defects", "good"),
    "OPE-01-D1": ("good", "untagged", "minimal"),
    "OPE-01-D2": (None, None, "good"),
    "OPE-02-D1": (None, "defects", "good"),
    "OPE-03-D1": (None, None, "good"),
    "OPE-04-D1": ("good", "untagged", None),
    "OPE-04-D2": ("good", "various", "untagged"),
    "OPE-05-D1": ("long", "long_no_outline", "good"),
    "OPE-05-D2": ("good", None, "minimal"),
    "OPE-05-D3": (None, None, "good"),
    "OPE-07-D1": ("good", "untagged", "minimal"),
    "OPE-07-D2": ("good", "various", "minimal"),
    "OPE-08-D1": ("good", "mut_tabs_removed", "minimal"),
    "OPE-09-D1": ("good", None, "minimal"),
    "OPE-10-D1": ("good", "defects", "minimal"),
    "UND-01-D1": ("good", "untagged", None),
    "UND-01-D2": ("good", "mut_lang_wrong", "untagged"),
    "UND-01-D3": ("good", "german_en", "untagged"),
    "UND-03-D1": ("good", "mut_unicode_destroyed", "scanned"),
    "UND-03-D2": ("good", "mut_spaces_as_kerning", "untagged"),
    "UND-03-D3": (None, None, "good"),          # ADR-0017: no ActualText in the fixtures; fail/pass cases in test_coherence_checks
    "PER-09-D3": (None, None, "good"),          # one-column fixtures; cases in test_coherence_checks
    "PER-13-D3": ("good", None, "minimal"),
    "UND-04-D1": ("minimal", "good", None),
    "UND-07-D1": (None, "defects", "good"),
    "UND-08-D1": ("good", "defects", "minimal"),
    "UND-09-D1": ("various", "defects", "good"),
    "UND-10-D1": (None, None, "good"),
    "ROB-01-D1": ("good", "defects", "minimal"),
    "ROB-02-D1": (None, None, "minimal"),
}
# Regeln, deren anwendbarer Fall per Design nur 'inconclusive' liefern kann (manuell prüfbar)
INCONCLUSIVE_CASES = {"OPE-03-D1": "defects", "UND-10-D1": "defects", "ROB-02-D1": "defects", "OPE-01-D2": "defects",
                      "PER-17-D1": "defects", "PER-05-D1": "various"}


@pytest.mark.parametrize("rule_id", sorted(CASES))
def test_rule_cases(rule_id, evaluated):
    p, f, na = CASES[rule_id]
    if p:
        assert rule(evaluated(p), rule_id).status == "pass", (rule_id, "pass", p, [x.message for x in rule(evaluated(p), rule_id).findings][:5])
    if f:
        r = rule(evaluated(f), rule_id)
        assert r.status == "fail", (rule_id, "fail", f, r.status, [x.message for x in r.findings][:5])
    if na:
        r = rule(evaluated(na), rule_id)
        assert r.status == "not_applicable", (rule_id, "na", na, r.status, [x.message for x in r.findings][:5])


@pytest.mark.parametrize("rule_id", sorted(k for k, v in INCONCLUSIVE_CASES.items() if v))
def test_manual_only_cases_are_inconclusive_not_pass(rule_id, evaluated):
    r = rule(evaluated(INCONCLUSIVE_CASES[rule_id]), rule_id)
    assert r.status == "inconclusive", (rule_id, r.status)


def test_every_d_rule_has_a_case():
    from pdfeval.catalog import default_catalog
    d_rules = {r.rule_id for r in default_catalog().rules if r.test_type == "D" and not r.rule_id.endswith("-V1")}
    assert d_rules <= set(CASES), sorted(d_rules - set(CASES))


def test_detached_tree_is_not_tagged_content(evaluated):
    """Regression (Test Files, 'ungetaggt'-Beispiel): StructTreeRoot ohne /K, Inhalt mit MCIDs, ParentTree verweist ins Leere."""
    rep = evaluated("mut_tree_detached")
    for rid in ("PER-06-D1", "PER-06-D3", "PER-03-D1"):
        assert rule(rep, rid).status == "fail", (rid, rule(rep, rid).status)


def test_validator_rules(evaluated):
    good = evaluated("good")
    assert rule(good, "PER-01-V1").status == "pass"
    assert rule(evaluated("mut_alt_removed"), "PER-01-V1").status == "fail"
    assert rule(evaluated("mut_markinfo_removed"), "PER-06-V1").status == "fail"
    no_vera = evaluated("good", use_verapdf=False)
    assert all(rule(no_vera, r.rule_id).status == "inconclusive" for q in no_vera.requirements for r in q.rules if r.rule_id.endswith("V1"))


def test_no_rule_passes_without_running(evaluated):
    rep = evaluated("good", use_verapdf=False)
    for q in rep.requirements:
        for r in q.rules:
            if r.status == "pass":
                assert r.test_type == "D" and r.instances["pass"] > 0, r.rule_id
            if r.test_type == "S":
                assert r.status in ("inconclusive", "not_applicable"), r.rule_id  # kein Modell -> nie pass


def test_rotated_text_flagged(tmp_path):
    """Regression (Test Files, Titelblatt 'lehrreich'): rotierter Text wird erkannt, damit der OCR-Abgleich nicht fälschlich fail meldet."""
    from reportlab.pdfgen import canvas
    from pdfeval.facts import extract
    p = tmp_path / "rot.pdf"
    c = canvas.Canvas(str(p))
    c.drawString(72, 700, "Horizontal text line")
    c.saveState(); c.translate(300, 400); c.rotate(30); c.drawString(0, 0, "Rotated text line"); c.restoreState()
    c.save()
    g = extract(p).pages[0].glyphs
    horiz = [x for x in g if x.bbox[1] > 690]
    rot = [x for x in g if x.bbox[1] < 690]
    assert horiz and not any(x.rotated for x in horiz)
    assert rot and all(x.rotated for x in rot)
