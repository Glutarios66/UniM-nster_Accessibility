from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def fixtures_dir(tmp_path_factory) -> Path:
    """Fresh synthetic fixtures generated for the test session (reproducible)."""
    from pdfa11y.devtools.fixtures import generate_all
    d = tmp_path_factory.mktemp("fixtures")
    generate_all(d)
    return d


@pytest.fixture(scope="session", autouse=True)
def isolated_home(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    os.environ["PDFA11Y_HOME"] = str(home)
    os.environ.pop("PDFA11Y_DATABASE_URL", None)
    os.environ["PDFA11Y_ALLOW_EXTERNAL_AI"] = "false"
    os.environ["PDFA11Y_API_AUTH"] = "off"  # API tests without keys; test_api_auth.py turns it on explicitly
    os.environ["PDFA11Y_PADDLE_CMD"] = "false"  # never start the real PaddleOCR (models, minutes) in unit tests
    os.environ["PDFA11Y_RAPIDOCR_CMD"] = "false"  # nor RapidOCR (D47); OCR in unit tests falls back to Tesseract
    os.environ["PDFA11Y_OCR_ENGINE"] = ""  # the pipeline YAML as written, not a local .env choice
    os.environ["PDFA11Y_PDFEVAL"] = "off"  # pdfeval after every run (D40) only in test_pdfeval_hook.py
    for k in ("PDFA11Y_LLM_PROVIDER", "PDFA11Y_VLM_PROVIDER"):
        os.environ.pop(k, None)
    from pdfa11y.infrastructure.settings import reset_settings_cache
    reset_settings_cache()
    yield home
    shutil.rmtree(home, ignore_errors=True)


@pytest.fixture()
def svc():
    from pdfa11y.application.services import Service
    return Service()


def verapdf_available() -> bool:
    return shutil.which("verapdf") is not None


def tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


requires_verapdf = pytest.mark.skipif(not verapdf_available(), reason="veraPDF not installed")
requires_tesseract = pytest.mark.skipif(not tesseract_available(), reason="tesseract not installed")
