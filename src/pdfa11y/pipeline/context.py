from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:  # pragma: no cover
    from pdfa11y.adapters.ai.gateway import AIGateway
    from pdfa11y.infrastructure.settings import Settings


@dataclass
class StageContext:
    run_id: str
    work_dir: Path
    source_pdf: Path
    settings: "Settings"
    working_pdf: Optional[Path] = None
    output_pdf: Optional[Path] = None
    ai: Optional["AIGateway"] = None
    logger: logging.Logger = field(default_factory=lambda: logging.getLogger("pdfa11y.run"))
    shared: dict[str, Any] = field(default_factory=dict)
    pipeline_name: str = ""

    def __post_init__(self) -> None:
        self.work_dir.mkdir(parents=True, exist_ok=True)
        if self.working_pdf is None:
            self.working_pdf = self.source_pdf

    def path(self, name: str) -> Path:
        p = self.work_dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
