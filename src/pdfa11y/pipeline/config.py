"""Declarative, validated pipeline configuration (YAML)."""

from __future__ import annotations

import hashlib
import json
from importlib import resources
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from pdfa11y.ports.stage import STAGE_ORDER, Stage

CONDITIONS = {"always", "needs_ocr", "has_figures", "has_tables", "complex", "tagged", "untagged", "maybe_formulas"}


class StepConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: Stage
    adapter: str
    params: dict[str, Any] = Field(default_factory=dict)
    when: str = "always"
    optional: bool = False  # unavailable capability -> step recorded as unavailable, run continues
    fallback: list[str] = Field(default_factory=list)  # alternative adapters (same stage), tried in order
    timeout_s: Optional[int] = None
    cache: Optional[bool] = None  # override pipeline cache policy for this step

    @model_validator(mode="after")
    def _check_when(self) -> "StepConfig":
        if self.when not in CONDITIONS:
            raise ValueError(f"unknown condition '{self.when}', allowed: {sorted(CONDITIONS)}")
        return self


class RouterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    routes: dict[str, str]  # route name -> pipeline name
    uncaptioned_figures_min: int = 1
    formula_chars_min: int = 20  # characters in math fonts
    prefer_genai: bool = True
    # D56: captioned figures get VLM alt text through the route "figures" (baseline + GenAI for figures only);
    # without the route or this switch they keep the caption as provisional alt text (R4)
    captioned_figures_genai: bool = True
    # D66: documents routed by R3/R4 take the route "baseline_title" (baseline + GenAI title step) when an LLM is
    # available; the step itself only acts when no usable title exists
    title_genai: bool = True


class CacheConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    stages: list[Stage] = Field(default_factory=lambda: [Stage.PARSE, Stage.TEXT_RECOVERY, Stage.LAYOUT])


class PipelineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    version: str = "1"
    description: str = ""
    kind: Literal["standard", "auto"] = "standard"
    strategy: str = ""  # human label: deterministic|hybrid|image_first|preserve|auto
    steps: list[StepConfig]
    router: Optional[RouterConfig] = None
    cache: CacheConfig = Field(default_factory=CacheConfig)
    default_timeout_s: int = 900
    validation_profile: str = "auto"

    @model_validator(mode="after")
    def _structure(self) -> "PipelineConfig":
        if not self.steps:
            raise ValueError("pipeline has no steps")
        order = {s: i for i, s in enumerate(STAGE_ORDER)}
        last = -1
        for st in self.steps:
            o = order[st.stage]
            if o < last:
                raise ValueError(f"step {st.adapter}: stage {st.stage.value} out of order")
            last = o
        if self.kind == "auto" and self.router is None:
            raise ValueError("auto pipeline requires a router section")
        return self

    def config_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()[:16]


def builtin_pipeline_dir() -> Path:
    return Path(str(resources.files("pdfa11y.config").joinpath("pipelines")))


def list_pipeline_files(extra_dirs: Optional[list[Path]] = None) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for d in [builtin_pipeline_dir(), *(extra_dirs or [])]:
        for p in sorted(Path(d).glob("*.yaml")):
            out[p.stem] = p
    return out


def load_pipeline(name_or_path: str, extra_dirs: Optional[list[Path]] = None) -> PipelineConfig:
    p = Path(name_or_path)
    if p.suffix in (".yaml", ".yml") and p.exists():
        path = p
    else:
        files = list_pipeline_files(extra_dirs)
        if name_or_path not in files:
            raise KeyError(f"unknown pipeline '{name_or_path}'; available: {sorted(files)}")
        path = files[name_or_path]
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return apply_ocr_engine(PipelineConfig.model_validate(data))


OCR_ENGINES = ("rapidocr", "paddleocr", "easyocr", "tesseract_ocr")
_OCR_ONLY_PARAMS = {"rapidocr": {"model_size"}}  # parameters only one engine accepts


def apply_ocr_engine(cfg: PipelineConfig, engine: Optional[str] = None) -> PipelineConfig:
    """Put the configured OCR engine (PDFA11Y_OCR_ENGINE) first in every default OCR chain of ``cfg``.

    Only ``text_recovery`` steps whose candidates contain at least two OCR engines are changed (the chains of
    baseline, hybrid and auto); single-engine comparison pipelines such as ``paddleocr`` or ``rapidocr`` stay as they
    are. The other candidates keep their order as fallbacks; parameters the new first engine does not accept are
    dropped. The change is part of the pipeline configuration and therefore of its hash.
    """
    if engine is None:
        from pdfa11y.infrastructure.settings import get_settings
        engine = get_settings().ocr_engine
    if not engine:
        return cfg
    if engine not in OCR_ENGINES:
        raise ValueError(f"PDFA11Y_OCR_ENGINE='{engine}' unknown; allowed: {', '.join(OCR_ENGINES)}")
    for st in cfg.steps:
        cands = [st.adapter, *st.fallback]
        if st.stage != Stage.TEXT_RECOVERY or sum(c in OCR_ENGINES for c in cands) < 2 or st.adapter == engine:
            continue
        foreign = set().union(*(v for k, v in _OCR_ONLY_PARAMS.items() if k != engine))
        st.params = {k: v for k, v in st.params.items() if k not in foreign}
        st.fallback = [c for c in cands if c != engine]
        st.adapter = engine
    return cfg
