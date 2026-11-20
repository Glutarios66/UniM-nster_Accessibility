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


def _external(name: str) -> Capability:
    """External layout tools (adapters/structure/external.py). Heavy tools run in isolated environments via uv."""
    import importlib.util
    import os
    import shutil
    java = shutil.which("java")
    if name == "java":
        return Capability("java", bool(java), java or "java not on PATH")
    if name == "opendataloader":
        ok = bool(java) and importlib.util.find_spec("opendataloader_pdf") is not None
        return Capability(name, ok, "opendataloader-pdf + Java" if ok else
                          "needs Java 11+ and the extra: uv sync --extra opendataloader")
    if name == "docling":
        cmd = os.environ.get("PDFA11Y_DOCLING_CMD")
        ok = (bool(cmd) or shutil.which("uv") is not None) and cmd not in ("false", "off")
        return Capability(name, ok, cmd or "isolated environment via uv (docling==2.142.0; models downloaded on first run)")
    if name == "doclayout_yolo":
        w = os.environ.get("PDFA11Y_DOCLAYOUT_YOLO_WEIGHTS")
        ok = bool(w) and os.path.exists(w) and shutil.which("uv") is not None
        return Capability(name, ok, w if ok else "set PDFA11Y_DOCLAYOUT_YOLO_WEIGHTS to a trusted .pt weights file")
    if name in ("easyocr", "paddleocr", "rapidocr"):
        env = {"easyocr": "PDFA11Y_EASYOCR_CMD", "paddleocr": "PDFA11Y_PADDLE_CMD", "rapidocr": "PDFA11Y_RAPIDOCR_CMD"}[name]
        cmd = os.environ.get(env)
        ok = (bool(cmd) or shutil.which("uv") is not None) and cmd not in ("false", "off")  # "false" switches a tool off
        pins = {"easyocr": "easyocr==1.7.2", "paddleocr": "paddleocr==3.7.0, paddlepaddle==3.3.1",
                "rapidocr": "rapidocr==3.10.0, onnxruntime==1.31.0"}[name]
        return Capability(name, ok, cmd or f"isolated environment via uv ({pins}; models downloaded on first run)")
    return Capability(name, False, "unknown capability")


def get_capability(name: str) -> Capability:
    if name in ("java", "opendataloader", "docling", "doclayout_yolo", "easyocr", "paddleocr", "rapidocr"):
        return _external(name)
    if name == "tesseract":
        return _tesseract()
    if name == "verapdf":
        return _verapdf()
    if name in ("llm", "vlm"):
        return _ai(name)
    if name == "pdfeval":
        from pdfa11y.adapters.validation.pdfeval_runner import PDFEVAL_DIR, command
        cmd = command()
        return Capability("pdfeval", cmd is not None, " ".join(cmd) if cmd else
                          f"not installed ({PDFEVAL_DIR / '.venv'} missing; uv sync in pdfeval/ or PDFA11Y_PDFEVAL_CMD)",
                          info={"mode": "deterministic only, after every run (D40)"})
    return Capability(name, False, "unknown capability")


def capabilities_report() -> dict[str, dict[str, Any]]:
    return {n: asdict(get_capability(n)) for n in ("verapdf", "tesseract", "llm", "vlm", "pdfeval",
                                                   "java", "opendataloader", "docling", "doclayout_yolo",
                                                   "easyocr", "paddleocr", "rapidocr")}


def reset_capability_cache() -> None:
    _tesseract.cache_clear()
    from pdfa11y.adapters.validation.verapdf import discover
    discover.cache_clear()
