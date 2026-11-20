"""REST API with a user's own AI key (X-AI-Key): validation, use in the run, never stored, redacted."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fake_anthropic import FakeAnthropic
from test_genai import responder_factory

USER_KEY = "sk-ant-user-owned-test-key-0123456789"


def _h(plain, ai_key=None):
    h = {"X-API-Key": plain}
    if ai_key:
        h["X-AI-Key"] = ai_key
    return h


def _post(c, pdf: Path, headers, pipeline="image_first", options='{"ai_provider": "anthropic", "no_cache": true}'):
    with open(pdf, "rb") as fh:
        return c.post("/jobs/remediate", headers=headers, files={"file": (pdf.name, fh, "application/pdf")},
                      data={"pipeline": pipeline, "options": options})


@pytest.fixture()
def ai_server_env(monkeypatch):
    """Server side: external AI allowed, no Anthropic key of the server (the user's key must be the one used)."""
    from pdfa11y.infrastructure.settings import reset_settings_cache
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("PDFA11Y_ALLOW_EXTERNAL_AI", "true")
    monkeypatch.setenv("PDFA11Y_AI_MAX_RETRIES", "0")
    monkeypatch.setenv("PDFA11Y_LLM_PROVIDER", "none")
    monkeypatch.setenv("PDFA11Y_VLM_PROVIDER", "none")
    reset_settings_cache()
    yield
    reset_settings_cache()


def test_own_ai_key_validation(ai_server_env, svc, fixtures_dir):
    from pdfa11y.api.app import create_app
    from pdfa11y.api.auth import KeyStore
    from pdfa11y.infrastructure.secrets import VAULT
    ks = KeyStore(svc.db)
    _, no_ai = ks.create("no-ai", allow_ai=False, pipelines=["image_first"])
    _, ai = ks.create("ai", allow_ai=True, pipelines=["image_first"])
    pdf = fixtures_dir / "pilot" / "german.pdf"
    before = len(VAULT)
    with TestClient(create_app(svc, embedded_worker=False, auth=True)) as c:
        assert _post(c, pdf, _h(no_ai, USER_KEY)).status_code == 403                       # no GenAI permission
        assert _post(c, pdf, _h(ai, USER_KEY), options="{}").status_code == 422            # key without provider
        assert _post(c, pdf, _h(ai)).status_code == 422                                     # provider without key
        assert _post(c, pdf, _h(ai, USER_KEY)).status_code == 503                           # no embedded worker
        caps = c.get("/capabilities", headers=_h(ai)).json()["own_ai_keys"]
        assert set(caps["providers"]) == {"openai", "anthropic", "gemini"} and caps["roles"] == ["llm", "vlm"]
    assert len(VAULT) == before                                                             # nothing left behind


def test_own_ai_key_is_used_and_never_stored(ai_server_env, svc, fixtures_dir, monkeypatch):
    from pdfa11y.api.app import create_app
    from pdfa11y.api.auth import KeyStore
    _, plain = KeyStore(svc.db).create("ai", allow_ai=True, pipelines=["image_first"])
    para = {"role": "paragraph", "level": 0, "bbox": [50, 40, 950, 950], "text_start": "Leitfaden für barrierefreie",
            "alt_text": "", "confidence": 0.8}
    state = {"regions": [[para]]}
    with FakeAnthropic(responder_factory(state)) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        with TestClient(create_app(svc, embedded_worker=True, auth=True)) as c:
            r = _post(c, fixtures_dir / "pilot" / "german.pdf", _h(plain, USER_KEY))
            assert r.status_code == 202, r.text
            run_id = r.json()["run_ids"][0]
            for _ in range(240):
                run = c.get(f"/runs/{run_id}", headers=_h(plain)).json()
                if run["status"] not in ("queued", "running"):
                    break
                time.sleep(0.5)
    assert run["status"] in ("succeeded", "partial"), run.get("error")
    def sent_key(q):  # anthropic SDK 2.x sends the key as a bearer token, older versions as x-api-key
        h = {k.lower(): v for k, v in q["headers"].items()}
        return h.get("x-api-key") or h.get("authorization", "").removeprefix("Bearer ")
    sent = [sent_key(q) for q in fake.requests]
    assert sent and set(sent) == {USER_KEY}                       # the user's key, not a server key
    from pdfa11y.infrastructure.db import Run
    with svc.db.session() as s:
        opts = s.get(Run, run_id).options
    assert opts["byok"]["provider"] == "anthropic" and opts["byok"]["model"] == "claude-opus-5-5"
    assert USER_KEY not in str(opts)
    # the key is in no file of the database or the storage (runs, snapshots, ledger, logs)
    home = Path(svc.settings.home)
    # scanned in a separate process: opening and closing the SQLite file in this process would release the POSIX
    # locks of the open connections (and corrupt the shared test database)
    scan = ("import sys, pathlib; k = sys.argv[2].encode(); "
            "print([str(f) for f in pathlib.Path(sys.argv[1]).rglob('*') if f.is_file() and k in f.read_bytes()])")
    out = subprocess.run([sys.executable, "-c", scan, str(home), USER_KEY], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_worker_without_the_key_fails_the_run(svc, fixtures_dir):
    """A run whose key is not in this process's vault (other worker, restart) fails with a clear message."""
    from pdfa11y.workers.worker import drain
    doc = svc.ingest(fixtures_dir / "pilot" / "german.pdf", "german.pdf")
    _, runs = svc.submit("remediate", [doc.id], ["image_first"],
                         {"byok": {"ref": "byok-unknown", "provider": "anthropic", "model": "claude-opus-5-5"}})
    drain(svc, concurrency=1)
    run = svc.get_run(runs[0].id)
    assert run["status"] == "failed" and "no longer available" in run["error"]


def test_keys_are_redacted_from_ai_errors():
    from pdfa11y.adapters.ai.base import AIUnavailable
    from pdfa11y.adapters.ai.gateway import AIGateway
    from pdfa11y.infrastructure.secrets import redact, register
    register("my-own-gemini-key-value-42")
    assert "my-own-gemini-key" not in redact("401: invalid key my-own-gemini-key-value-42")
    assert "sk-proj-abcdef123456" not in redact("Incorrect API key provided: sk-proj-abcdef123456")

    class Failing:
        name, model, local = "openai", "gpt-5.5", False

        def generate_json(self, req):
            raise AIUnavailable("HTTP 401: Incorrect API key provided: sk-proj-abcdefghijklmnop")

    gw = AIGateway(allow_external=True)
    gw._providers["llm"] = Failing()
    from pdfa11y.adapters.ai.base import AIRequest
    from pydantic import BaseModel
    with pytest.raises(AIUnavailable) as ei:
        gw.call("llm", AIRequest(purpose="t", system="s", user_text="u", schema={}), BaseModel, "structure")
    assert "sk-proj" not in str(ei.value) and "sk-proj" not in gw.ledger[0]["error"]
