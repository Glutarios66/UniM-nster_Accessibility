"""Gemeinsame Bausteine der deterministischen Prüfungen."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Optional

from pdfeval.facts import DocumentFacts, StructElem

Status = Literal["pass", "fail", "not_applicable", "inconclusive"]


@dataclass
class Finding:
    status: Status
    message: str
    method: str
    page: Optional[int] = None  # 0-basiert intern; im Bericht 1-basiert
    obj: Optional[str] = None  # PDF-Objektbezug, z. B. "12 0 R" oder "Annot p1#3"
    element: Optional[str] = None  # Strukturbezug, z. B. "Figure #17 (Document/Sect/Figure)"
    evidence: Optional[str] = None
    hint: Optional[str] = None


CheckFn = Callable[["CheckContext", Any], list[Finding]]
REGISTRY: dict[str, CheckFn] = {}


def check(name: str):
    def deco(fn: CheckFn) -> CheckFn:
        if name in REGISTRY:
            raise ValueError(f"duplicate implementation {name}")
        REGISTRY[name] = fn
        return fn
    return deco


@dataclass
class CheckContext:
    facts: DocumentFacts
    thresholds: dict[str, Any]
    sampling: dict[str, Any]
    verapdf: Optional[dict] = None  # Ergebnis von pdfeval.verapdf.run_all
    standard: str = "ua2"  # Bewertungsmaßstab: ua1 (PDF 1.x, ISO 14289-1) oder ua2 (PDF 2.0, ISO 14289-2)
    renderer: Any = None
    tesseract_bin: Optional[str] = field(default_factory=lambda: shutil.which("tesseract"))
    cache: dict[str, Any] = field(default_factory=dict)

    # -- Struktur-Hilfen ----------------------------------------------------
    def role(self, e: StructElem) -> str:
        return e.role or e.raw_role

    def path_of(self, idx: int) -> str:
        parts = []
        cur: Optional[int] = idx
        guard = 0
        while cur is not None and guard < 50:
            e = self.facts.elems[cur]
            parts.append(self.role(e))
            cur = e.parent
            guard += 1
        return "/".join(reversed(parts))

    def elem_label(self, idx: int) -> str:
        e = self.facts.elems[idx]
        og = f" {e.objgen[0]} {e.objgen[1]} R" if e.objgen else ""
        return f"{self.role(e)} #{idx}{og} ({self.path_of(idx)})"

    def elems_with_role(self, *roles: str) -> list[StructElem]:
        return [e for e in self.facts.elems if self.role(e) in roles]

    def mcid_owner(self) -> dict:
        if "mcid_owner" not in self.cache:
            self.cache["mcid_owner"] = self.facts.mcid_owner()
        return self.cache["mcid_owner"]

    def elem_of_mcid(self, page: int, mcid: Optional[int]) -> Optional[int]:
        if mcid is None:
            return None
        owners = self.mcid_owner().get((page, mcid))
        return owners[0] if owners else None

    def ancestors_roles(self, idx: Optional[int]) -> list[str]:
        out = []
        guard = 0
        while idx is not None and guard < 100:
            e = self.facts.elems[idx]
            out.append(self.role(e))
            idx = e.parent
            guard += 1
        return out

    def body_size(self) -> float:
        if "body_size" not in self.cache:
            from collections import Counter
            c: Counter = Counter()
            for p in self.facts.pages:
                for g in p.glyphs:
                    if g.render_mode not in (3, 7) and g.text.strip():
                        c[round(g.size * 2) / 2] += 1
            self.cache["body_size"] = c.most_common(1)[0][0] if c else 10.0
        return self.cache["body_size"]


PLACEHOLDER_ALT = re.compile(
    r"^\s*(image|img|picture|pic|photo|graphic|grafik|bild|abbildung|figure|fig\.?|chart|diagram|icon|logo|"
    r"untitled|placeholder|alt|alt text|description|beschreibung)?\s*[-_#]?\s*\d*\s*$"
    r"|\.(png|jpe?g|gif|tiff?|bmp|svg|emf|wmf)\s*$"
    r"|^\s*[\W_]+\s*$", re.I)


def is_placeholder_alt(text: Optional[str]) -> bool:
    if text is None:
        return True
    t = text.strip()
    return len(t) < 3 or bool(PLACEHOLDER_ALT.search(t))


def bbox_union(boxes):
    boxes = list(boxes)
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def overlap(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0
