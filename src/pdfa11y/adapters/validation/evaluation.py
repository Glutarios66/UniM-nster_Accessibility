"""Aggregation of check results into a requirement-level evaluation report."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field

from pdfa11y.adapters.validation.checks import CheckResult, CheckStatus
from pdfa11y.ir.models import utcnow

PRIORITY_WEIGHT = {"high": 3, "medium": 2, "low": 1}
TECHNICAL_METHOD_PREFIXES = ("structural:", "verapdf:")


class Requirement(BaseModel):
    id: str
    principle: str
    title: str
    priority: str = "medium"
    checks: list[str] = Field(default_factory=list)
    implementation: str = "implemented"
    note: Optional[str] = None


@lru_cache(maxsize=1)
def load_catalogue() -> list[Requirement]:
    text = resources.files("pdfa11y.config").joinpath("requirements.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    return [Requirement.model_validate(r) for r in data["requirements"]]


class RequirementResult(BaseModel):
    id: str
    title: str
    priority: str
    implementation: str
    applicable: Optional[bool]
    status: str
    methods: list[str]
    check_ids: list[str]
    evidence: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    conflicts: list[str] = Field(default_factory=list)
    semantic_score: Optional[float] = None


class EvaluationReport(BaseModel):
    report_version: str = "1.0"
    created: str = Field(default_factory=utcnow)
    pdf: str
    pdf_sha256: Optional[str] = None
    methods: dict[str, dict[str, Any]] = Field(default_factory=dict)
    checks: list[CheckResult] = Field(default_factory=list)
    requirements: list[RequirementResult] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    conformance_claim: dict[str, Any] = Field(default_factory=dict)
    disclaimer: str = (
        "Technical checks verify machine-checkable structure only. veraPDF results cover the machine-verifiable "
        "subset of the selected profile and do not establish semantic correctness (e.g. alt-text quality, reading "
        "order). GenAI scores are model judgments, not ground truth. The experimental score is a research metric "
        "inspired by WCAG 3 and is NOT a WCAG 3 conformance level."
    )


def _status_of(checks: list[CheckResult], req: Requirement) -> tuple[str, Optional[bool], list[str]]:
    conflicts: list[str] = []
    if not checks:
        return ("unsupported" if req.implementation == "unsupported" else "not_tested"), None, conflicts
    applicable = [c for c in checks if c.status != CheckStatus.NOT_APPLICABLE]
    if not applicable:
        return "not_applicable", False, conflicts
    ran = [c for c in applicable if c.status not in (CheckStatus.NOT_RUN, CheckStatus.NOT_TESTED, CheckStatus.UNSUPPORTED)]
    if not ran:
        return "not_tested", True, conflicts
    fails = [c for c in ran if c.status == CheckStatus.FAIL and c.severity == "error"]
    warns = [c for c in ran if c.status == CheckStatus.WARNING or (c.status == CheckStatus.FAIL and c.severity != "error")]
    passes = [c for c in ran if c.status == CheckStatus.PASS]
    inconc = [c for c in ran if c.status == CheckStatus.INCONCLUSIVE]
    by_method: dict[str, set[str]] = {}
    for c in ran:
        by_method.setdefault(c.method.split(":")[0], set()).add(c.status.value)
    if len({("fail" if "fail" in s else "pass") for s in by_method.values()}) > 1:
        conflicts.append("methods disagree: " + ", ".join(f"{m}={sorted(s)}" for m, s in sorted(by_method.items())))
    if fails:
        return "fail", True, conflicts
    if warns:
        return "warning", True, conflicts
    if passes:
        return "pass", True, conflicts
    if inconc:
        return "inconclusive", True, conflicts
    return "not_tested", True, conflicts


def aggregate(pdf: str, checks: list[CheckResult], methods: dict[str, dict[str, Any]],
              pdf_sha256: Optional[str] = None, conformance_claim: Optional[dict] = None,
              timing: Optional[dict[str, float]] = None) -> EvaluationReport:
    cat = load_catalogue()
    rep = EvaluationReport(pdf=pdf, pdf_sha256=pdf_sha256, methods=methods, checks=checks,
                           conformance_claim=conformance_claim or {})
    for req in cat:
        rel = [c for c in checks if req.id in c.requirement_ids]
        status, applicable, conflicts = _status_of(rel, req)
        sem = [c.score for c in rel if c.score is not None]
        rep.requirements.append(RequirementResult(
            id=req.id, title=req.title, priority=req.priority, implementation=req.implementation,
            applicable=applicable, status=status, methods=sorted({c.method for c in rel}),
            check_ids=[c.check_id for c in rel], evidence=[e for c in rel for e in c.evidence][:6],
            confidence=min([c.confidence for c in rel], default=0.0), conflicts=conflicts,
            semantic_score=round(sum(sem) / len(sem), 3) if sem else None))
    rep.metrics = compute_metrics(rep, timing)
    return rep


def compute_metrics(rep: EvaluationReport, timing: Optional[dict[str, float]] = None) -> dict[str, Any]:
    reqs = rep.requirements
    tested = [r for r in reqs if r.status in ("pass", "fail", "warning")]
    tech_checks = [c for c in rep.checks if c.method.startswith(TECHNICAL_METHOD_PREFIXES)
                   and c.status in (CheckStatus.PASS, CheckStatus.FAIL, CheckStatus.WARNING)]
    tech_pass = sum(1 for c in tech_checks if c.status == CheckStatus.PASS)
    struct_checks = [c for c in rep.checks if c.method.startswith("structural:") and c.applicable
                     and c.status in (CheckStatus.PASS, CheckStatus.FAIL, CheckStatus.WARNING)]
    vera = rep.methods.get("verapdf", {})
    sem_scores = [c.score for c in rep.checks if c.method.startswith("genai:") and c.score is not None]
    # experimental, WCAG3-inspired weighted score over tested requirements
    num = den = 0.0
    critical = 0
    for r in tested:
        w = PRIORITY_WEIGHT.get(r.priority, 1)
        den += w
        num += w * {"pass": 1.0, "warning": 0.5, "fail": 0.0}[r.status]
        if r.status == "fail" and r.priority == "high":
            critical += 1
    m: dict[str, Any] = {
        "requirements_total": len(reqs),
        "requirements_pass": sum(r.status == "pass" for r in reqs),
        "requirements_fail": sum(r.status == "fail" for r in reqs),
        "requirements_warning": sum(r.status == "warning" for r in reqs),
        "requirements_not_applicable": sum(r.status == "not_applicable" for r in reqs),
        "requirements_not_tested": sum(r.status == "not_tested" for r in reqs),
        "requirements_unsupported": sum(r.status == "unsupported" for r in reqs),
        "requirements_with_conflicts": sum(1 for r in reqs if r.conflicts),
        "structural_checks_pass_rate": round(sum(c.status == CheckStatus.PASS for c in struct_checks) / len(struct_checks), 4)
        if struct_checks else None,
        "technical_check_pass_rate": round(tech_pass / len(tech_checks), 4) if tech_checks else None,
        "verapdf_ran": bool(vera.get("ran")),
        "verapdf_profile": vera.get("profile"),
        "verapdf_compliant": vera.get("compliant") if vera.get("ran") else None,
        "verapdf_failed_rules": vera.get("failed_rules") if vera.get("ran") else None,
        "verapdf_failed_checks": vera.get("failed_checks") if vera.get("ran") else None,
        "semantic_mean_score_0_3": round(sum(sem_scores) / len(sem_scores), 3) if sem_scores else None,
        "semantic_evaluated": bool(sem_scores),
        "critical_failures": critical,
        "experimental_wcag3_inspired_score": round(100 * num / den, 1) if den else None,
        "experimental_score_note": "research metric over tested requirements only; not a WCAG 3 Bronze/Silver/Gold rating",
    }
    if timing:
        m["timing_s"] = timing
    return m
