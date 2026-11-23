"""A short outage of the model endpoint must not switch a document to the path without GenAI (batch of
2026-11-22 13:40: the first 7 of 44 documents lost the LLM). The model list is retried and cached."""

from __future__ import annotations

import httpx
import pytest

from pdfa11y.adapters.ai import openai_compat
from pdfa11y.adapters.ai.unigpt_provider import UniGPTProvider


class _Resp:
    def __init__(self, status: int, ids=("gemma-4-31B-it",)):
        self.status_code = status
        self._ids = ids

    def json(self):
        return {"data": [{"id": i} for i in self._ids]}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("UNIGPT_API_KEY", "test-key")
    monkeypatch.setattr(openai_compat, "MODELS_BACKOFF_S", 0.0)
    openai_compat._MODELS_CACHE.clear()
    yield
    openai_compat._MODELS_CACHE.clear()


def _seq(monkeypatch, answers):
    calls = []

    def get(url, headers=None, timeout=None):
        calls.append(url)
        a = answers[min(len(calls) - 1, len(answers) - 1)]
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(openai_compat.httpx, "get", get)
    return calls


def test_transient_errors_are_retried_and_success_is_cached(monkeypatch):
    calls = _seq(monkeypatch, [httpx.ReadTimeout("slow"), _Resp(503), _Resp(200)])
    p = UniGPTProvider("gemma-4-31B-it")
    assert p.model_ids() == ["gemma-4-31B-it"] and len(calls) == 3
    assert p.configured()[0] and len(calls) == 3  # second check answered from the cache


def test_lasting_outage_and_rejected_key_stay_unavailable(monkeypatch):
    calls = _seq(monkeypatch, [httpx.ConnectError("down")])
    ok, why = UniGPTProvider("gemma-4-31B-it").configured()
    assert not ok and "not reachable" in why and len(calls) == 1 + openai_compat.MODELS_RETRIES
    openai_compat._MODELS_CACHE.clear()
    calls = _seq(monkeypatch, [_Resp(401)])
    ok, why = UniGPTProvider("gemma-4-31B-it").configured()
    assert not ok and "rejected the key" in why and len(calls) == 1  # no retry on a refused key
