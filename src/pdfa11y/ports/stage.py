"""Port definitions for pipeline stage adapters."""

from __future__ import annotations

import abc
import enum
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Optional

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:  # pragma: no cover
    from pdfa11y.ir.models import DocumentIR
    from pdfa11y.pipeline.context import StageContext


class Stage(str, enum.Enum):
    """The six functional stages of the processing model (plus optional text recovery)."""

    PARSE = "parse"
    TEXT_RECOVERY = "text_recovery"  # optional OCR stage between parsing and layout
    LAYOUT = "layout"
    STRUCTURE = "structure"
    ENRICH = "enrich"
    WRITE = "write"
    VALIDATE = "validate"


STAGE_ORDER = [
    Stage.PARSE, Stage.TEXT_RECOVERY, Stage.LAYOUT, Stage.STRUCTURE, Stage.ENRICH,
    Stage.WRITE, Stage.VALIDATE,
]


class StageStatus(str, enum.Enum):
    OK = "ok"
    PARTIAL = "partial"  # ran, but some sub-features could not be applied
    SKIPPED = "skipped"  # intentionally not run (condition false)
    UNAVAILABLE = "unavailable"  # required capability missing (e.g. no model configured)
    FAILED = "failed"


class AdapterUnavailable(RuntimeError):
    """Raised when an adapter's required capability is not available at run time."""


@dataclass
class StageResult:
    ir: Optional["DocumentIR"]
    status: StageStatus = StageStatus.OK
    summary: str = ""
    counts: dict[str, int] = field(default_factory=dict)
    artifacts: dict[str, Path] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    usage: dict[str, Any] = field(default_factory=dict)  # tokens/cost for AI adapters


class AdapterParams(BaseModel):
    """Base class for adapter parameter models (validated from pipeline YAML)."""

    model_config = ConfigDict(extra="forbid")


class StageAdapter(abc.ABC):
    """An interchangeable implementation of one stage.

    Subclasses declare ``name``, ``stage``, ``version``, the capabilities they
    require and a pydantic ``Params`` model.  ``run`` receives the IR produced by
    the previous stage and returns a (possibly new) IR.
    """

    name: ClassVar[str]
    stage: ClassVar[Stage]
    version: ClassVar[str] = "1"
    description: ClassVar[str] = ""
    requires: ClassVar[tuple[str, ...]] = ()
    uses_genai: ClassVar[bool] = False
    deterministic: ClassVar[bool] = True
    Params: ClassVar[type[AdapterParams]] = AdapterParams

    def parse_params(self, raw: dict[str, Any] | None) -> AdapterParams:
        return self.Params.model_validate(raw or {})

    @abc.abstractmethod
    def run(self, ir: Optional["DocumentIR"], ctx: "StageContext", params: AdapterParams) -> StageResult:
        ...
