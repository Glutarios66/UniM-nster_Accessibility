"""Adapter registry: names -> implementations, capabilities and static validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from pydantic import ValidationError

from pdfa11y.infrastructure.capabilities import get_capability
from pdfa11y.ports.stage import StageAdapter


@dataclass
class ValidationIssue:
    step: int
    adapter: str
    message: str
    level: str = "error"  # error | warning


_REGISTRY: dict[str, type[StageAdapter]] = {}


def register(cls: type[StageAdapter]) -> type[StageAdapter]:
    if cls.name in _REGISTRY and _REGISTRY[cls.name] is not cls:
        raise ValueError(f"adapter name collision: {cls.name}")
    _REGISTRY[cls.name] = cls
    return cls


def _load_builtin() -> None:
    if _REGISTRY:
        return
    from pdfa11y.adapters.ai.stage_adapters import (
        GenAIAltText, LLMStructureRefiner, VLMPageStructure,
    )
    from pdfa11y.adapters.ai.long_description import GenAILongDescription
    from pdfa11y.adapters.ai.title import GenAITitle
    from pdfa11y.adapters.ai.tables import GenAITables
    from pdfa11y.adapters.structure.tableformer import TableFormerTables
    from pdfa11y.adapters.enrich.contrast import ContrastRepair
    from pdfa11y.adapters.enrich.formulas import FormulaRecognition
    from pdfa11y.adapters.enrich.navigation import NavigationLinks
    from pdfa11y.adapters.enrich.rule_semantics import RuleSemantics
    from pdfa11y.adapters.enrich.strikethrough import Strikethrough
    from pdfa11y.adapters.enrich.word_spaces import WordSpaces
    from pdfa11y.adapters.layout.pdfminer_layout import PdfminerGroundedLayout
    from pdfa11y.adapters.ocr.tesseract import NoTextRecovery, TesseractOCR
    from pdfa11y.adapters.parsing.pikepdf_parser import PikePDFParser
    from pdfa11y.adapters.structure.existing_tags import ExistingTagsStructure
    from pdfa11y.adapters.structure.rule_based import RuleBasedStructure
    from pdfa11y.adapters.validation.stage_adapters import (
        ConformanceGate, GroundTruthValidator, StructuralValidator, VeraPDFValidator,
    )
    from pdfa11y.adapters.ocr.external_ocr import EasyOCRText, PaddleOCRText, RapidOCRText
    from pdfa11y.adapters.structure.external import (
        DocLayoutYoloStructure, DoclingStructure, OpenDataLoaderStructure, PaddleLayoutStructure,
    )
    from pdfa11y.adapters.writer.opendataloader_writer import OpenDataLoaderTaggedWriter
    from pdfa11y.adapters.writer.pikepdf_writer import PikePDFStructWriter

    for cls in (PikePDFParser, TesseractOCR, NoTextRecovery, PdfminerGroundedLayout, RuleBasedStructure,
                ExistingTagsStructure, LLMStructureRefiner, VLMPageStructure, RuleSemantics, GenAIAltText,
                PikePDFStructWriter, ConformanceGate, StructuralValidator, VeraPDFValidator, GroundTruthValidator,
                NavigationLinks, OpenDataLoaderStructure, DoclingStructure, DocLayoutYoloStructure,
                OpenDataLoaderTaggedWriter, EasyOCRText, PaddleOCRText, PaddleLayoutStructure, FormulaRecognition,
                GenAITables, GenAILongDescription, ContrastRepair, RapidOCRText, WordSpaces, GenAITitle,
                TableFormerTables, Strikethrough):
        register(cls)


def get_adapter(name: str) -> StageAdapter:
    _load_builtin()
    if name not in _REGISTRY:
        raise KeyError(f"unknown adapter '{name}'; available: {sorted(_REGISTRY)}")
    return _REGISTRY[name]()


def all_adapters() -> dict[str, type[StageAdapter]]:
    _load_builtin()
    return dict(_REGISTRY)


def missing_capabilities(adapter: StageAdapter) -> list[str]:
    return [c for c in adapter.requires if not get_capability(c).available]


def validate_pipeline(cfg, check_capabilities: bool = True) -> list[ValidationIssue]:
    """Static validation: adapters exist, match their stage, params validate, capabilities present."""
    _load_builtin()
    issues: list[ValidationIssue] = []
    stages_seen = set()
    for i, st in enumerate(cfg.steps):
        stages_seen.add(st.stage)
        for name in [st.adapter, *st.fallback]:
            cls = _REGISTRY.get(name)
            if cls is None:
                issues.append(ValidationIssue(i, name, f"unknown adapter '{name}'"))
                continue
            if cls.stage != st.stage:
                issues.append(ValidationIssue(i, name, f"adapter '{name}' implements stage '{cls.stage.value}', "
                                                       f"not '{st.stage.value}'"))
                continue
            try:
                cls().parse_params(st.params if name == st.adapter else {})
            except ValidationError as exc:
                issues.append(ValidationIssue(i, name, f"invalid params: {exc.errors()[:3]}"))
            if check_capabilities:
                miss = missing_capabilities(cls())
                if miss:
                    lvl = "warning" if (st.optional or st.fallback) else "error"
                    issues.append(ValidationIssue(i, name, f"missing capabilities {miss}", lvl))
    from pdfa11y.ports.stage import Stage
    if cfg.kind == "standard":
        if Stage.PARSE not in stages_seen and stages_seen != {Stage.VALIDATE}:
            issues.append(ValidationIssue(-1, "-", "pipeline must start with a parse stage"))
        writer_modes = {st.params.get("mode", "auto") for st in cfg.steps if st.adapter == "pikepdf_struct_writer"}
        if Stage.WRITE in stages_seen and Stage.STRUCTURE not in stages_seen and writer_modes != {"metadata"}:
            issues.append(ValidationIssue(-1, "-", "write stage requires a structure stage"))
    return issues


def adapter_catalogue() -> list[dict]:
    out = []
    for name, cls in sorted(all_adapters().items()):
        a = cls()
        miss: Optional[list[str]] = missing_capabilities(a)
        out.append({"name": name, "stage": cls.stage.value, "version": cls.version, "description": cls.description,
                    "requires": list(cls.requires), "missing": miss, "available": not miss,
                    "uses_genai": cls.uses_genai, "deterministic": cls.deterministic,
                    "params_schema": cls.Params.model_json_schema()})
    return out
