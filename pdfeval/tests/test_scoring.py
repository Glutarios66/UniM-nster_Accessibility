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
    assert compute([core_ok, low], CFG)["conformance_status"] == "baseline_not_met"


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
