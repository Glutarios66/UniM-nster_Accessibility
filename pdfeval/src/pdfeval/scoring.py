"""Scoring nach versionierter Konfiguration (catalog/scoring.yaml)."""

from __future__ import annotations

import itertools
import statistics
from typing import Any, Optional

CONCLUSIVE = ("pass", "fail")


def requirement_aggregate(req, rules: list[dict]) -> dict[str, Any]:
    """rules: [{'test_type','status','score'}]. Returns status, t, s, applicable, tested."""
    d = [r for r in rules if r["test_type"] == "D" and r["status"] in CONCLUSIVE and r["score"] is not None]
    s = [r for r in rules if r["test_type"] == "S" and r["status"] in CONCLUSIVE and r["score"] is not None]
    t_score = round(statistics.mean(r["score"] for r in d), 4) if d else None
    s_score = round(statistics.mean(r["score"] for r in s), 4) if s else None
    applicable_rules = [r for r in rules if r["status"] != "not_applicable"]
    applicable = bool(applicable_rules)
    tested = applicable and all(r["status"] in CONCLUSIVE for r in applicable_rules)
    if any(r["status"] == "fail" and r["test_type"] == "D" for r in rules):
        status = "fail"  # GenAI überstimmt nie ein deterministisches fail
    elif any(r["status"] == "fail" for r in rules):
        status = "fail"
    elif any(r["status"] == "inconclusive" for r in applicable_rules):
        status = "inconclusive"
    elif not applicable:
        status = "not_applicable"
    else:
        status = "pass"
    return {"status": status, "t_score": t_score, "s_score": s_score, "applicable": applicable, "tested": tested,
            "technical_tested": applicable and all(r["status"] in CONCLUSIVE for r in applicable_rules if r["test_type"] == "D"),
            "semantic_tested": applicable and all(r["status"] in CONCLUSIVE for r in applicable_rules if r["test_type"] == "S")}


def weighted(values: list[tuple[float, Optional[float]]]) -> Optional[float]:
    vals = [(w, v) for w, v in values if v is not None]
    if not vals:
        return None
    return round(sum(w * v for w, v in vals) / sum(w for w, _ in vals), 4)


def compute(requirements: list[dict], cfg, integrity_failed: bool = False, alpha: Optional[float] = None,
            weights: Optional[dict[str, float]] = None, s_skipped: bool = False) -> dict[str, Any]:
    """s_skipped: GenAI was skipped because a cap fixes Q regardless of S (runner._q_fixed_without_s)."""
    """requirements: [{'id','tier','blocker','report_only','status','t_score','s_score','applicable','tested', 'rules':[...]}]"""
    a = cfg.alpha if alpha is None else alpha
    w = weights or cfg.weights
    T = weighted([(w[r["tier"]], r["t_score"]) for r in requirements])
    S = weighted([(w[r["tier"]], r["s_score"]) for r in requirements])
    cov = {}
    for tier in ("core", "supplemental"):
        app = [r for r in requirements if r["tier"] == tier and r["applicable"]]
        cov[tier] = round(sum(1 for r in app if r["tested"]) / len(app), 4) if app else None
        cov[f"{tier}_counts"] = {"applicable": len(app), "tested": sum(1 for r in app if r["tested"])}
    app_all = [r for r in requirements if r["applicable"]]
    cov["overall"] = round(sum(1 for r in app_all if r["tested"]) / len(app_all), 4) if app_all else None
    cov["technical"] = round(sum(1 for r in app_all if r["technical_tested"]) / len(app_all), 4) if app_all else None
    cov["semantic"] = round(sum(1 for r in app_all if r["semantic_tested"]) / len(app_all), 4) if app_all else None
    notes = []
    blocker_fail = [r["id"] for r in requirements if r["id"] in cfg.blocker_requirements and
                    any(x["test_type"] == "D" and x["status"] == "fail" for x in r["rules"])]
    caps = ([cfg.blocker_cap] if blocker_fail else []) + ([cfg.integrity_cap] if integrity_failed else [])
    if S is None and s_skipped and T is not None and caps and a * T >= min(caps):
        Q = round(min(caps), 4)
        q_status = "capped"
        notes.append(f"Q = {Q} unabhängig von S (Deckel greift, α·T ≥ Deckel); GenAI-Bewertung übersprungen")
    elif T is None or S is None:
        Q = None
        q_status = "not_computable"
        notes.append("Q nicht berechenbar: " + ("T fehlt" if T is None else "S fehlt (keine konklusive GenAI-Bewertung)"))
    else:
        Q = round(a * T + (1 - a) * S, 4)
        q_status = "computed"
        if cov["core"] is not None and cov["core"] < cfg.coverage_min_core:
            q_status = "provisional"
            notes.append(f"Core-Coverage {cov['core']:.0%} < {cfg.coverage_min_core:.0%}: Q vorläufig")
    if Q is not None and blocker_fail and Q > cfg.blocker_cap:
        Q = cfg.blocker_cap
        notes.append(f"Blocker-Fail {blocker_fail}: Q auf {cfg.blocker_cap} begrenzt")
    if Q is not None and integrity_failed and Q > cfg.integrity_cap:
        Q = cfg.integrity_cap
        notes.append(f"integrity_failed: Q auf {cfg.integrity_cap} begrenzt")
    return {"T": T, "S": S, "Q": Q, "q_status": q_status, "alpha": a, "weights": dict(w), "coverage": cov,
            "blocker_failures": blocker_fail, "notes": notes,
            "conformance_status": conformance(requirements, cfg),
            "conformance_status_strict": conformance_strict(requirements, cfg),
            "assessments": assessments(requirements, cfg)}


ASSESSMENT_DEFAULTS = {"d_met": 0.95, "d_minor": 0.80, "s_minor": 0.50, "strict_blockers": True}


def assess(req: dict, cfg) -> Optional[str]:
    """Dreistufiges Urteil einer Anforderung (ADR-0014): ``met``, ``minor`` (Einzelmängel), ``not_met``;
    None ohne konklusive Regel. Die schlechteste Regel entscheidet:
    * D-Regel ``fail`` mit Instanzwert >= d_met: toleriert (met); >= d_minor: minor; darunter not_met;
    * S-Regel ``fail`` (Wert < semantic_pass_threshold) mit Wert >= s_minor: minor; darunter not_met;
    * Blocker-Anforderungen (PER-06, PER-19): jeder Fehler ist not_met (strict_blockers true/"all"); mit
      strict_blockers "deterministic" (Konfiguration 1.6.0, ADR-0025) nur ein Fehler einer D-Regel, S-Regeln werden wie
      bei anderen Anforderungen abgestuft;
    * eine S-Regel mit kritischem Befund (Item an oder unter ihrer critical_max_score) ist immer not_met (ADR-0025)."""
    c = {**ASSESSMENT_DEFAULTS, **(getattr(cfg, "conformance", None) or {})}
    rules = req.get("rules") or []
    if not any(x["status"] in CONCLUSIVE for x in rules):
        return None
    s_min = float(getattr(cfg, "core_semantic_threshold", 0.75))
    fails = [x for x in rules if x["status"] == "fail" or (x["test_type"] == "S" and x["status"] in CONCLUSIVE
                                                            and x.get("score") is not None and x["score"] < s_min)]
    if not fails:
        return "met"
    if any(x.get("critical") for x in fails):
        return "not_met"
    sb = c["strict_blockers"]
    if req.get("blocker") and (sb is True or sb == "all"
                               or (sb == "deterministic" and any(x["test_type"] == "D" for x in fails))):
        return "not_met"
    rank = {"met": 0, "minor": 1, "not_met": 2}
    worst = "met"
    for x in fails:
        v = x.get("score")
        v = 0.0 if v is None else float(v)
        if x["test_type"] == "D":
            a = "met" if v >= c["d_met"] else "minor" if v >= c["d_minor"] else "not_met"
        else:
            a = "minor" if v >= c["s_minor"] else "not_met"
        worst = max(worst, a, key=rank.__getitem__)
    return worst


def assessments(requirements: list[dict], cfg) -> dict[str, Optional[str]]:
    return {r["id"]: assess(r, cfg) for r in requirements}


def conformance(requirements: list[dict], cfg) -> str:
    """Konformitätsstatus seit Konfiguration 1.4.0 (ADR-0014): Einzelmängel machen ein Core Requirement nicht mehr
    'nicht erfüllt', sondern ergeben 'baseline_met_with_findings'."""
    core = [r for r in requirements if r["tier"] == "core" and not r.get("report_only")]
    supp = [r for r in requirements if r["tier"] == "supplemental" and not r.get("report_only")]
    a = {r["id"]: assess(r, cfg) for r in core}
    if any(v == "not_met" for v in a.values()):
        return "baseline_not_met"
    if any(any(x["status"] == "inconclusive" for x in r["rules"]) for r in core):
        return "baseline_incomplete"
    if any(v == "minor" for v in a.values()):
        return "baseline_met_with_findings"
    if all(all(x["status"] in ("pass", "not_applicable") for x in r["rules"]) for r in supp):
        return "baseline_met_plus"
    return "baseline_met"


def conformance_strict(requirements: list[dict], cfg) -> str:
    """Bisherige strenge Regel (bis Konfiguration 1.3.0): ein Fail einer Core-Regel -> baseline_not_met."""
    core = [r for r in requirements if r["tier"] == "core" and not r.get("report_only")]
    supp = [r for r in requirements if r["tier"] == "supplemental" and not r.get("report_only")]
    core_fail = any(any(x["status"] == "fail" for x in r["rules"]) for r in core)
    low_sem = any(r["s_score"] is not None and r["s_score"] < cfg.core_semantic_threshold for r in core)
    if core_fail or low_sem:
        return "baseline_not_met"
    if any(any(x["status"] == "inconclusive" for x in r["rules"]) for r in core):
        return "baseline_incomplete"
    if all(all(x["status"] in ("pass", "not_applicable") for x in r["rules"]) for r in supp):
        return "baseline_met_plus"
    return "baseline_met"


def kendall_tau(a: list[str], b: list[str]) -> float:
    pos = {x: i for i, x in enumerate(b)}
    items = [x for x in a if x in pos]
    n = len(items)
    if n < 2:
        return 1.0
    conc = disc = 0
    for i, j in itertools.combinations(range(n), 2):
        s = (pos[items[i]] - pos[items[j]])
        conc += s < 0
        disc += s > 0
    return round((conc - disc) / (n * (n - 1) / 2), 4)


def sensitivity(reports: list[dict], cfg) -> dict[str, Any]:
    """Recompute Q for a grid of alpha/weights; compare document rankings with the default configuration."""
    def ranking(results):
        scored = sorted(((r["Q"] if r["Q"] is not None else -1.0, name) for name, r in results.items()), key=lambda x: (-x[0], x[1]))
        return [n for _, n in scored]
    base = {rep["input"]["file"]: compute(rep["_req_rows"], cfg, rep["integrity"]["status"] == "integrity_failed") for rep in reports}
    base_rank = ranking(base)
    grid = []
    for a in cfg.sensitivity["alphas"]:
        for wc in cfg.sensitivity["core_weights"]:
            for ws in cfg.sensitivity["supplemental_weights"]:
                res = {rep["input"]["file"]: compute(rep["_req_rows"], cfg, rep["integrity"]["status"] == "integrity_failed",
                                                     alpha=a, weights={"core": wc, "supplemental": ws}) for rep in reports}
                rk = ranking(res)
                grid.append({"alpha": a, "core_weight": wc, "supplemental_weight": ws,
                             "Q": {k: v["Q"] for k, v in res.items()}, "ranking": rk, "ranking_changed": rk != base_rank,
                             "kendall_tau_vs_default": kendall_tau(rk, base_rank)})
    return {"default": {"alpha": cfg.alpha, "weights": cfg.weights, "ranking": base_rank,
                        "Q": {k: v["Q"] for k, v in base.items()}},
            "grid": grid, "any_ranking_change": any(g["ranking_changed"] for g in grid)}
