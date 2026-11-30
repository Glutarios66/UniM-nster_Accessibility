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
    NOT_RUN = "not_run"
    UNSUPPORTED = "unsupported"
    INCONCLUSIVE = "inconclusive"


class CheckResult(BaseModel):
    check_id: str
    title: str
    requirement_ids: list[str]
    method: str
    status: CheckStatus
    severity: str = "error"
    applicable: bool = True
    measured: dict[str, Any] = Field(default_factory=dict)
    evidence: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    failure_kind: Optional[str] = None
    score: Optional[float] = None
