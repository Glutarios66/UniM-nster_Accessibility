"""Versioniertes JSON-Berichtsschema (Pydantic -> JSON Schema: docs/report.schema.json)."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

REPORT_SCHEMA_VERSION = "1.4.0"  # 1.1: informatives Navigationsprofil; 1.2: Item-Methode/Läufe/Grenzfall, scores.S_basis, q_status capped;
# 1.3: Belegklasse je Regel (evidence_class) und evidence_summary; 1.4: assessment je Anforderung,
# Status baseline_met_with_findings, scores.conformance_status_strict (ADR-0014)
RuleStatus = Literal["pass", "fail", "not_applicable", "inconclusive"]
# Belegklasse eines nicht bestandenen Regelergebnisses (pdfeval/docs/evaluation-report.md, Abschnitt Belegklassen):
# confirmed = deterministisch belegter Fehler, plausible_risk = Fehler nach Modellurteil, unverified = nicht entscheidbar
EvidenceClass = Literal["confirmed", "plausible_risk", "unverified"]


class FindingOut(BaseModel):
    status: RuleStatus
    message: str
    method: str
    page: Optional[int] = None  # 1-basiert
    object: Optional[str] = None
    element: Optional[str] = None
    evidence: Optional[str] = None
    hint: Optional[str] = None


class SemanticItemOut(BaseModel):
    item_id: str
    page: Optional[int] = None
    element: Optional[str] = None
    status: Literal["scored", "inconclusive"]
    median: Optional[float] = None
    scores: list[int] = Field(default_factory=list)
    score_range: Optional[int] = None
    rationale: Optional[str] = None
    evidence: Optional[str] = None
    confidence: Optional[float] = None
    reason: Optional[str] = None
    method: Literal["genai", "deterministic"] = "genai"
    runs: int = 0
    borderline: bool = False


class SemanticDetail(BaseModel):
    applicable_items: int
    sampled_items: int
    coverage: Optional[float]
    items: list[SemanticItemOut]
    reason: Optional[str] = None
    critical_items: int = 0  # ADR-0025: Items an oder unter der kritischen Rubrikstufe der Regel


class RuleResult(BaseModel):
    rule_id: str
    version: str
    title: str
    test_type: Literal["D", "S"]
    implementation: str
    status: RuleStatus
    score: Optional[float] = None
    instances: dict[str, int]
    findings: list[FindingOut]
    findings_truncated: bool = False
    semantic: Optional[SemanticDetail] = None
    error: Optional[str] = None
    references: dict[str, list[str]]
    evidence_class: Optional[EvidenceClass] = None  # None bei pass / not_applicable
    resolved_by: Optional[str] = None  # ADR-0026: offene Kandidaten von dieser konklusiven S-Regel beurteilt


class RequirementResult(BaseModel):
    id: str
    title: str
    title_de: str
    principle: str
    guideline: str
    tier: Literal["core", "supplemental"]
    type: Literal["D", "S", "H"]
    blocker: bool
    report_only: bool
    references: dict[str, list[str]]
    discrepancies: list[str]
    applicable: bool
    tested: bool
    status: RuleStatus
    t_score: Optional[float]
    s_score: Optional[float]
    rules: list[RuleResult]
    action_hints: list[str]
    # Berichtsschema 1.4: dreistufiges Urteil (ADR-0014); None ohne konklusive Regel
    assessment: Optional[Literal["met", "minor", "not_met"]] = None


class Report(BaseModel):
    report_schema_version: str = REPORT_SCHEMA_VERSION
    generated_at: str
    input: dict[str, Any]
    scores: dict[str, Any]
    conformance_status: str
    conformance_disclaimer: str
    headline_status: str
    integrity: dict[str, Any]
    requirements: list[RequirementResult]
    validator: dict[str, Any]
    semantic: dict[str, Any]
    methodology: dict[str, Any]
    limitations: list[str]
    manual_review: list[dict[str, Any]]
    deterministic_digest: str
    navigation: dict[str, Any] = {}  # informativ, nicht Teil von T/S/Q (pdfeval.navigation)
    evidence_summary: dict[str, Any] = {}  # Regeln je Belegklasse; ändert keinen Score
