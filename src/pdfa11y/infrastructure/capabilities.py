"""Discovery of external capabilities (validators, OCR, AI providers)."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Any, Optional

from pdfa11y.infrastructure.settings import get_settings


@dataclass
class Capability:
    name: str
    available: bool
    detail: str = ""
    version: Optional[str] = None
    info: dict[str, Any] = field(default_factory=dict)


@lru_cache(maxsize=1)
def _tesseract() -> Capability:
    s = get_settings()
    path = shutil.which(s.tesseract_bin)
    if not path:
        return Capability("tesseract", False, f"'{s.tesseract_bin}' not found")
    try:
        v = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30)
        langs = subprocess.run([path, "--list-langs"], capture_output=True, text=True, timeout=30)
        lang_list = [l.strip() for l in langs.stdout.splitlines()[1:] if l.strip()]
        ver = (v.stdout or v.stderr).split("\n")[0].replace("tesseract", "").strip()
        return Capability("tesseract", True, path, ver, {"languages": lang_list})
    except (OSError, subprocess.SubprocessError) as exc:
        return Capability("tesseract", False, str(exc))


def _verapdf() -> Capability:
    from pdfa11y.adapters.validation.verapdf import discover
    info = discover(get_settings().verapdf_bin)
    return Capability("verapdf", info.available, info.error or (info.binary or ""), info.version,
                      {"profiles": info.profiles})


def _ai(role: str) -> Capability:
    from pdfa11y.adapters.ai.gateway import provider_status
    st = provider_status(role)
    return Capability(role, st["available"], st["detail"], None, st)


def get_capability(name: str) -> Capability:
    if name == "tesseract":
        return _tesseract()
    if name == "verapdf":
        return _verapdf()
    if name in ("llm", "vlm", "evaluator_llm", "evaluator_vlm"):
        return _ai(name)
    return Capability(name, False, "unknown capability")


def capabilities_report() -> dict[str, dict[str, Any]]:
    return {n: asdict(get_capability(n)) for n in ("verapdf", "tesseract", "llm", "vlm", "evaluator_llm", "evaluator_vlm")}


def reset_capability_cache() -> None:
    _tesseract.cache_clear()
    from pdfa11y.adapters.validation.verapdf import discover
    discover.cache_clear()
