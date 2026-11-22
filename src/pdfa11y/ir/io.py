"""Stable JSON export/import of the IR, with explicit schema-version migration."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from .models import IR_SCHEMA_VERSION, DocumentIR

# Migration registry: maps a *source* schema version to a function that upgrades
# a raw JSON dict by one step and returns (new_version, new_dict).  Each schema
# change that is not backwards compatible MUST bump IR_SCHEMA_VERSION and add a
# migration from the previous version here.  See docs/ir.md.
Migration = Callable[[dict[str, Any]], tuple[str, dict[str, Any]]]
MIGRATIONS: dict[str, Migration] = {}


def _migrate_0_9_to_1_0(d: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    # 0.9 (pre-release) stored decisions under "routing"; 1.0 uses "decisions".
    if "routing" in d and "decisions" not in d:
        d["decisions"] = d.pop("routing")
    d["schema_version"] = "1.0.0"
    return "1.0.0", d


MIGRATIONS["0.9.0"] = _migrate_0_9_to_1_0


def _migrate_1_0_to_1_1(d: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    # 1.1 only adds optional annotation fields (generated navigation links) and the Reference role:
    # every 1.0 document is a valid 1.1 document.
    d["schema_version"] = "1.1.0"
    return "1.1.0", d


MIGRATIONS["1.0.0"] = _migrate_1_0_to_1_1


def _migrate_1_1_to_1_2(d: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    # 1.2 only adds the optional TextSpan fields space_char_after / space_char_before (D52); in a 1.1 document they
    # are absent (None), and word_spaces then falls back to space_after.
    d["schema_version"] = "1.2.0"
    return "1.2.0", d


MIGRATIONS["1.1.0"] = _migrate_1_1_to_1_2


def _migrate_1_2_to_1_3(d: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    # 1.3 only adds the optional Annotation fields dest_resolves (None = not checked) and removed (False), D67.
    d["schema_version"] = "1.3.0"
    return "1.3.0", d


MIGRATIONS["1.2.0"] = _migrate_1_2_to_1_3


class IRVersionError(ValueError):
    pass


def migrate(raw: dict[str, Any]) -> dict[str, Any]:
    version = raw.get("schema_version")
    if version is None:
        raise IRVersionError("IR JSON lacks schema_version")
    guard = 0
    while version != IR_SCHEMA_VERSION:
        if version not in MIGRATIONS:
            raise IRVersionError(f"No migration path from IR schema {version} to {IR_SCHEMA_VERSION}")
        version, raw = MIGRATIONS[version](raw)
        guard += 1
        if guard > 50:
            raise IRVersionError("migration loop")
    return raw


def ir_to_json(doc: DocumentIR, indent: int | None = 1) -> str:
    """Deterministic JSON (sorted keys) so that diffs and hashes are stable."""
    data = doc.model_dump(mode="json", exclude_none=False)
    return json.dumps(data, indent=indent, sort_keys=True, ensure_ascii=False)


def ir_from_json(text: str) -> DocumentIR:
    raw = json.loads(text)
    raw = migrate(raw)
    return DocumentIR.model_validate(raw)


def save_ir(doc: DocumentIR, path: Path) -> str:
    text = ir_to_json(doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_ir(path: Path) -> DocumentIR:
    return ir_from_json(Path(path).read_text(encoding="utf-8"))


def ir_digest(doc: DocumentIR) -> str:
    return hashlib.sha256(ir_to_json(doc, indent=None).encode("utf-8")).hexdigest()
