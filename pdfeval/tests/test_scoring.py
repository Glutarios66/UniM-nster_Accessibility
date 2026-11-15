"""Bewertungslogik: Formeln, N/A/inconclusive, Blocker, Coverage, Konformitätsstatus, Sensitivität."""

from __future__ import annotations

from pdfeval.catalog import load_scoring
from pdfeval.scoring import compute, kendall_tau, requirement_aggregate, sensitivity

CFG = load_scoring()


def req(rid, tier, rules, blocker=False):
    agg = requirement_aggregate(None, rules)
    return {"id": rid, "tier": tier, "blocker": blocker, "report_only": False, **agg, "rules": rules}


D = lambda status, score=None: {"test_type": "D", "status": status, "score": score}
S = lambda status, score=None: {"test_type": "S", "status": status, "score": score}


def test_formulas():
    rows = [req("PER-01", "core", [D("pass", 1.0), S("pass", 1.0)]),
            req("UND-02", "supplemental", [S("fail", 0.5)]),
            req("PER-18", "core", [D("fail", 0.5)])]
    r = compute(rows, CFG)
    assert r["T"] == round((3 * 1.0 + 3 * 0.5) / 6, 4)
    assert r["S"] == round((3 * 1.0 + 1 * 0.5) / 4, 4)
    assert r["Q"] == round(0.5 * r["T"] + 0.5 * r["S"], 4)
    assert r["conformance_status"] == "baseline_not_met"


def test_na_and_inconclusive_excluded_but_reduce_coverage():
    rows = [req("PER-01", "core", [D("pass", 1.0), S("inconclusive")]),
            req("PER-05", "core", [D("not_applicable")]),
            req("PER-02", "core", [S("pass", 0.75)])]
    r = compute(rows, CFG)
    assert r["T"] == 1.0 and r["S"] == 0.75
    assert r["coverage"]["core"] == 0.5  # PER-01 inconclusive -> nicht vollständig geprüft; PER-05 N/A nicht im Nenner
    assert r["q_status"] == "provisional"
    assert r["conformance_status"] == "baseline_incomplete"


def test_no_q_without_s():
    r = compute([req("PER-06", "core", [D("pass", 1.0)]), req("PER-02", "core", [S("inconclusive")])], CFG)
    assert r["Q"] is None and r["q_status"] == "not_computable"


def test_blocker_caps_q():
    rows = [req("PER-06", "core", [D("fail", 0.9)], blocker=True), req("PER-02", "core", [S("pass", 1.0)])]
    r = compute(rows, CFG)
    assert r["Q"] == CFG.blocker_cap and r["blocker_failures"] == ["PER-06"]


def test_integrity_caps_q():
    rows = [req("PER-01", "core", [D("pass", 1.0)]), req("PER-02", "core", [S("pass", 1.0)])]
    assert compute(rows, CFG, integrity_failed=True)["Q"] == CFG.integrity_cap


def test_genai_never_overrides_deterministic_fail():
    agg = requirement_aggregate(None, [D("fail", 0.2), S("pass", 1.0)])
    assert agg["status"] == "fail"


def test_conformance_levels():
    core_ok = req("PER-01", "core", [D("pass", 1.0), S("pass", 1.0)])
    assert compute([core_ok, req("UND-02", "supplemental", [S("pass", 1.0)])], CFG)["conformance_status"] == "baseline_met_plus"
    assert compute([core_ok, req("UND-02", "supplemental", [S("fail", 0.25)])], CFG)["conformance_status"] == "baseline_met"
    low = req("PER-02", "core", [S("pass", 0.5)])  # status pass forced, but s < 0.75
    r = compute([core_ok, low], CFG)
    assert r["conformance_status"] == "baseline_met_with_findings" and r["assessments"]["PER-02"] == "minor"
    assert r["conformance_status_strict"] == "baseline_not_met"  # bisherige Regel (bis Konfiguration 1.3.0)


def test_three_level_assessment():
    """ADR-0014: Einzelfehler (D-Wert >= 0,95) toleriert, 0,80-0,95 bzw. S 0,50-0,75 Einzelmangel, darunter nicht
    erfüllt; die schlechteste Regel entscheidet; Blocker bleiben streng; Integrität und Deckel unverändert."""
    from pdfeval.scoring import assess
    ok = req("PER-01", "core", [D("pass", 1.0), S("pass", 1.0)])
    single = req("PER-08", "core", [D("fail", 0.97), D("pass", 1.0)])        # 1 von ~30 Instanzen
    minor_d = req("PER-09", "core", [D("fail", 0.9)])
    minor_s = req("OPE-04", "core", [S("fail", 0.5)])
    hard_d = req("UND-09", "core", [D("fail", 0.0), D("pass", 1.0), D("pass", 1.0), D("pass", 1.0), D("pass", 1.0)])
    hard_s = req("PER-13", "core", [S("fail", 0.25)])
    blocker = req("PER-06", "core", [D("fail", 0.99)], blocker=True)
    assert [assess(x, CFG) for x in (ok, single, minor_d, minor_s, hard_d, hard_s, blocker)] == \
        ["met", "met", "minor", "minor", "not_met", "not_met", "not_met"]
    assert hard_d["t_score"] == 0.8  # der Mittelwert würde den harten Fehler verdecken; die schlechteste Regel zählt
    assert assess(req("PER-05", "core", [D("not_applicable")]), CFG) is None
    st = lambda *rows: compute(list(rows), CFG)["conformance_status"]
    assert st(ok, single) == "baseline_met_plus"                      # Einzelfehler toleriert
    assert st(ok, single, minor_d, minor_s) == "baseline_met_with_findings"
    assert st(ok, minor_s, hard_s) == "baseline_not_met" and st(ok, blocker) == "baseline_not_met"
    assert compute([ok, single], CFG)["conformance_status_strict"] == "baseline_not_met"
    assert st(ok, minor_d, req("PER-02", "core", [S("inconclusive")])) == "baseline_incomplete"
    # monotone: ein schlechterer Wert führt nie zu einem besseren Urteil
    order = {"met": 0, "minor": 1, "not_met": 2}
    vals = [1.0, 0.99, 0.95, 0.94, 0.85, 0.8, 0.79, 0.5, 0.0]
    seq = [order[assess(req("X", "core", [D("fail" if v < 1 else "pass", v)]), CFG)] for v in vals]
    assert seq == sorted(seq)


def test_sensitivity_detects_ranking_change():
    def rep(name, t, s):
        return {"input": {"file": name}, "integrity": {"status": "not_performed"},
                "_req_rows": [req("PER-01", "core", [D("pass", t)]), req("UND-02", "supplemental", [S("pass", s)])]}
    reps = [rep("a.pdf", 1.0, 0.2), rep("b.pdf", 0.6, 1.0)]
    res = sensitivity(reps, CFG)
    assert res["any_ranking_change"] is True
    assert kendall_tau(["a", "b", "c"], ["a", "b", "c"]) == 1.0 and kendall_tau(["c", "b", "a"], ["a", "b", "c"]) == -1.0


def test_wcag_contrast_reference_values():
    from pdfeval.render import contrast_ratio
    assert round(contrast_ratio((0, 0, 0), (1, 1, 1)), 2) == 21.0
    assert round(contrast_ratio((1, 0, 0), (1, 1, 1)), 2) == 4.0
    assert round(contrast_ratio((0x77 / 255,) * 3, (1, 1, 1)), 2) == 4.48  # #777 auf Weiß knapp unter 4,5:1


def test_q_capped_without_s_when_s_cannot_change_it():
    """config 1.2.0: GenAI was skipped because a cap fixes Q (alpha*T >= cap): Q = cap, q_status 'capped'."""
    rows = [req("PER-06", "core", [D("fail", 0.9)], blocker=True), req("PER-02", "core", [S("inconclusive")])]
    r = compute(rows, CFG, s_skipped=True)
    assert r["Q"] == CFG.blocker_cap and r["q_status"] == "capped"
    # without the skip flag a missing S still means: Q not computable
    assert compute(rows, CFG)["Q"] is None
    # alpha*T below the cap: S would matter, so no Q without S
    low = [req("PER-06", "core", [D("fail", 0.5)], blocker=True), req("PER-02", "core", [S("inconclusive")])]
    assert compute(low, CFG, s_skipped=True)["Q"] is None
