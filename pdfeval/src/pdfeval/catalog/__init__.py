"""Katalog laden und validieren (Anforderungen, Regeln, Scoring, Validator-Mapping)."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Tier = Literal["core", "supplemental"]


class References(BaseModel):
    model_config = ConfigDict(extra="forbid")
    wcag22: list[str] = Field(default_factory=list)
    wcag3: list[str] = Field(default_factory=list)
    pdfua2: list[str] = Field(default_factory=list)
    wtpdf: list[str] = Field(default_factory=list)


class Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    principle: Literal["perceivable", "operable", "understandable", "robust"]
    guideline: str
    title: str
    title_de: str
    tier: Tier
    type: Literal["D", "S", "H"]
    blocker: bool = False
    report_only: bool = False
    references: References
    discrepancies: list[str] = Field(default_factory=list)


class AssessmentLogic(BaseModel):
    model_config = ConfigDict(extra="forbid")
    implementation: str
    description: str
    params: dict[str, Any] = Field(default_factory=dict)


class SemanticSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str
    prompt_version: str
    rubric: dict[int, str]
    max_items: int = 6
    params: dict[str, Any] = Field(default_factory=dict)
    # ADR-0025: Items mit Median <= critical_max_score sind kritische Befunde: die Regel scheitert unabhängig vom
    # Mittelwert, und die Anforderung gilt als nicht erfüllt
    critical_max_score: Optional[int] = None

    @model_validator(mode="after")
    def _rubric(self) -> "SemanticSpec":
        if sorted(self.rubric) != [0, 1, 2, 3, 4]:
            raise ValueError("rubric must define levels 0..4")
        return self


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_id: str
    requirement_id: str
    tier: Tier
    test_type: Literal["D", "S"]
    version: str
    title: str
    applicability: str
    test_input: list[str]
    expected_outcome: str
    assessment_logic: AssessmentLogic
    references: References
    remediation: Optional[str] = None
    semantic: Optional[SemanticSpec] = None
    # ADR-0026: eine D-Regel, die nur Kandidaten sammelt, die eine S-Regel derselben Anforderung beurteilt; ist die
    # S-Regel konklusiv, zählen die offenen (inconclusive) Kandidaten der D-Regel nicht mehr
    resolved_by: Optional[str] = None

    @model_validator(mode="after")
    def _semantic(self) -> "Rule":
        if self.test_type == "S" and self.semantic is None:
            raise ValueError(f"{self.rule_id}: S rule needs a semantic section")
        if self.test_type == "D" and self.semantic is not None:
            raise ValueError(f"{self.rule_id}: D rule must not have a semantic section")
        return self


class Catalog(BaseModel):
    catalog_version: str
    source: str
    requirements: list[Requirement]
    rules: list[Rule]
    digest: str

    def requirement(self, rid: str) -> Requirement:
        return next(r for r in self.requirements if r.id == rid)

    def rules_for(self, rid: str) -> list[Rule]:
        return [r for r in self.rules if r.requirement_id == rid]


class ScoringConfig(BaseModel):
    model_config = ConfigDict(extra="allow")
    config_version: str
    weights: dict[str, float]
    alpha: float
    semantic_pass_threshold: float
    core_semantic_threshold: float
    coverage_min_core: float
    blocker_requirements: list[str]
    blocker_cap: float
    integrity_cap: float
    semantic: dict[str, Any]
    sampling: dict[str, Any]
    thresholds: dict[str, Any]
    integrity: dict[str, Any]
    sensitivity: dict[str, Any]

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(), sort_keys=True).encode()).hexdigest()[:16]


class CatalogError(ValueError):
    pass


def _pkg_file(name: str) -> Path:
    return Path(str(resources.files("pdfeval.catalog").joinpath(name)))


def _validate(cat: Catalog) -> None:
    errors = []
    ids = [r.id for r in cat.requirements]
    if len(ids) != 43 or len(set(ids)) != 43:
        errors.append(f"expected 43 unique requirements, got {len(set(ids))}")
    rids = [r.rule_id for r in cat.rules]
    dup = {x for x in rids if rids.count(x) > 1}
    if dup:
        errors.append(f"duplicate rule ids {sorted(dup)}")
    for req in cat.requirements:
        rules = cat.rules_for(req.id)
        if not rules:
            errors.append(f"{req.id}: no rule")
            continue
        types = {r.test_type for r in rules}
        if req.type == "H" and types != {"D", "S"}:
            errors.append(f"{req.id}: type H needs D and S rules, has {sorted(types)}")
        if req.type == "D" and types != {"D"}:
            errors.append(f"{req.id}: type D must only have D rules")
        if req.type == "S" and types != {"S"}:
            errors.append(f"{req.id}: type S must only have S rules")
        for r in rules:
            if r.tier != req.tier:
                errors.append(f"{r.rule_id}: tier {r.tier} != requirement tier {req.tier}")
            if not r.rule_id.startswith(req.id + "-"):
                errors.append(f"{r.rule_id}: id prefix must be {req.id}")
            if r.resolved_by and r.resolved_by not in {x.rule_id for x in rules if x.test_type == "S"}:
                errors.append(f"{r.rule_id}: resolved_by {r.resolved_by} is no S rule of {req.id}")
    for r in cat.rules:
        if r.requirement_id not in ids:
            errors.append(f"{r.rule_id}: unknown requirement {r.requirement_id}")
    if errors:
        raise CatalogError("; ".join(errors))


def load_catalog(rules_dir: Optional[Path] = None, requirements_file: Optional[Path] = None) -> Catalog:
    req_path = requirements_file or _pkg_file("requirements.yaml")
    rdir = rules_dir or _pkg_file("rules")
    raw_req = yaml.safe_load(Path(req_path).read_text(encoding="utf-8"))
    rules: list[Rule] = []
    h = hashlib.sha256(Path(req_path).read_bytes())
    for f in sorted(Path(rdir).glob("*.yaml")):
        h.update(f.read_bytes())
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        rules.extend(Rule.model_validate(r) for r in data.get("rules", []))
    cat = Catalog(catalog_version=raw_req["catalog_version"], source=raw_req["source"],
                  requirements=[Requirement.model_validate(r) for r in raw_req["requirements"]],
                  rules=rules, digest=h.hexdigest()[:16])
    _validate(cat)
    return cat


@lru_cache(maxsize=1)
def default_catalog() -> Catalog:
    return load_catalog()


def load_scoring(path: Optional[Path] = None) -> ScoringConfig:
    p = path or _pkg_file("scoring.yaml")
    return ScoringConfig.model_validate(yaml.safe_load(Path(p).read_text(encoding="utf-8")))


def load_verapdf_mapping(path: Optional[Path] = None) -> dict[str, Any]:
    p = path or _pkg_file("verapdf_mapping.yaml")
    if not Path(p).exists():
        return {"mapping_version": None, "rules": {}}
    return yaml.safe_load(Path(p).read_text(encoding="utf-8"))
