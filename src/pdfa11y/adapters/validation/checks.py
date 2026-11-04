"""Common result model for evaluation checks."""

from __future__ import annotations

import enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class CheckStatus(str, enum.Enum):
    PASS = "pass"
    FAIL = "fail"
    WARNING = "warning"
    NOT_APPLICABLE = "not_applicable"
    NOT_TESTED = "not_tested"
    NOT_RUN = "not_run"  # the method (e.g. external validator) could not be executed
    UNSUPPORTED = "unsupported"
    INCONCLUSIVE = "inconclusive"


class CheckResult(BaseModel):
    check_id: str
    title: str
    requirement_ids: list[str]
    method: str  # e.g. "structural:pikepdf", "verapdf:ua1", "genai:semantic", "ground_truth"
    status: CheckStatus
    severity: str = "error"  # error|warning|info
    applicable: bool = True
    measured: dict[str, Any] = Field(default_factory=dict)
    evidence: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    failure_kind: Optional[str] = None  # absent_feature|invalid_implementation|inconclusive|validator_unavailable
    score: Optional[float] = None  # 0..3 for semantic checks
