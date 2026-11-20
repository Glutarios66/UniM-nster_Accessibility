"""Runtime settings loaded from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (does not override variables already set)."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


@dataclass
class Settings:
    home: Path
    database_url: str
    storage_dir: Path
    cache_dir: Path
    max_upload_mb: int = 100
    max_pages: int = 500
    run_timeout_s: int = 1800
    worker_concurrency: int = 2
    embedded_worker: bool = True
    verapdf_bin: str = "verapdf"
    tesseract_bin: str = "tesseract"
    # GenAI: external transmission of document content must be explicitly enabled.
    allow_external_ai: bool = False
    # REST API: "required" (every request except /health and the docs needs an API key) or "off" (local use)
    api_auth: str = "required"
    log_level: str = "INFO"
    # D40: deterministic pdfeval evaluation after every run (no GenAI)
    pdfeval_enabled: bool = True
    pdfeval_timeout_s: int = 900
    # First OCR engine of the default text-recovery chains (PDFA11Y_OCR_ENGINE); empty = as in the pipeline YAML
    # (RapidOCR since D47). Lets one machine keep e.g. PaddleOCR without changing the shared pipeline files.
    ocr_engine: str = ""
    extra: dict[str, str] = field(default_factory=dict)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    _load_dotenv(Path.cwd() / ".env")
    home = Path(os.environ.get("PDFA11Y_HOME", Path.cwd() / "var")).resolve()
    db = os.environ.get("PDFA11Y_DATABASE_URL", f"sqlite:///{home / 'pdfa11y.sqlite3'}")
    return Settings(
        home=home,
        database_url=db,
        storage_dir=Path(os.environ.get("PDFA11Y_STORAGE_DIR", home / "storage")).resolve(),
        cache_dir=Path(os.environ.get("PDFA11Y_CACHE_DIR", home / "cache")).resolve(),
        max_upload_mb=int(os.environ.get("PDFA11Y_MAX_UPLOAD_MB", "100")),
        max_pages=int(os.environ.get("PDFA11Y_MAX_PAGES", "500")),
        run_timeout_s=int(os.environ.get("PDFA11Y_RUN_TIMEOUT_S", "1800")),
        worker_concurrency=int(os.environ.get("PDFA11Y_WORKER_CONCURRENCY", "2")),
        embedded_worker=_env_bool("PDFA11Y_EMBEDDED_WORKER", True),
        verapdf_bin=os.environ.get("PDFA11Y_VERAPDF_BIN", "verapdf"),
        tesseract_bin=os.environ.get("PDFA11Y_TESSERACT_BIN", "tesseract"),
        allow_external_ai=_env_bool("PDFA11Y_ALLOW_EXTERNAL_AI", False),
        api_auth=os.environ.get("PDFA11Y_API_AUTH", "required").strip().lower(),
        log_level=os.environ.get("PDFA11Y_LOG_LEVEL", "INFO"),
        pdfeval_enabled=_env_bool("PDFA11Y_PDFEVAL", True),
        pdfeval_timeout_s=int(os.environ.get("PDFA11Y_PDFEVAL_TIMEOUT_S", "900")),
        ocr_engine=os.environ.get("PDFA11Y_OCR_ENGINE", "").strip().lower(),
    )


def reset_settings_cache() -> None:
    get_settings.cache_clear()
