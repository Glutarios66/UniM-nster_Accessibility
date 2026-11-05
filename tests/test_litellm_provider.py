"""LiteLLM-Proxy-Client ohne Netz: Modellfakten aus /model/info, Bildschutz, lokal/extern, Kosten, Budget."""

import httpx
import pytest

from pdfa11y.adapters.ai.base import AIImage, AIRequest, AIUnavailable
from pdfa11y.adapters.ai.gateway import AIGateway
from pdfa11y.adapters.ai.litellm_provider import LiteLLMProvider

SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"], "additionalProperties": False}
INFO = {"data": [
    {"model_name": "unigpt/gemma-4-31B-it", "model_info": {"supports_vision": True, "data_stays_local": False,
                                                           "cost_unit": "credits"}},
    {"model_name": "unigpt/gpt-oss-120b", "model_info": {"supports_vision": False, "min_output_tokens": 6000,
                                                         "cost_unit": "credits"}},
    {"model_name": "ollama/qwen2.5vl:7b", "model_info": {"supports_vision": True, "data_stays_local": True}},
    {"model_name": "claude-sonnet-5-5", "model_info": {"supports_vision": True, "cost_unit": "usd"}},
]}


class _R:
    def __init__(self, j=None, status=200, text="", headers=None):
        self.status_code, self._j, self.text, self.headers = status, j, text, headers or {}

    def json(self):
        return self._j


@pytest.fixture
def proxy(monkeypatch):
    monkeypatch.setenv("PDFA11Y_LITELLM_KEY", "sk-proxy-test")
    monkeypatch.delenv("PDFA11Y_LITELLM_URL", raising=False)
    calls = []

    def fake_get(url, headers=None, timeout=None):
        if url.endswith("/model/info"):
            return _R(INFO)
        return _R({"data": [{"id": m["model_name"]} for m in INFO["data"]]})

    def install(status=200, text="", cost="0.00042"):
        def fake_post(url, json=None, headers=None, timeout=None):
            calls.append({"url": url, "body": json, "headers": headers})
            if status != 200:
                return _R(status=status, text=text)
            return _R({"id": "c1", "model": json["model"],
                       "choices": [{"message": {"content": '{"x": 2}'}, "finish_reason": "stop"}],
                       "usage": {"prompt_tokens": 40, "completion_tokens": 4}},
                      headers={"x-litellm-response-cost": cost, "x-litellm-model-id": "dep-1",
                               "x-litellm-model-api-base": "https://gpt.uni-muenster.de/v1"})
        monkeypatch.setattr(httpx, "post", fake_post)
        return calls
    monkeypatch.setattr(httpx, "get", fake_get)
    return install


def _req(images=()):
    return AIRequest(purpose="t", system="sys", user_text="u", schema=SCHEMA, images=list(images), max_tokens=100)


def test_capabilities_come_from_proxy_model_info(proxy):
    proxy()
    assert LiteLLMProvider("unigpt/gemma-4-31B-it").supports_vision
    assert not LiteLLMProvider("unigpt/gpt-oss-120b").supports_vision
    assert LiteLLMProvider("ollama/qwen2.5vl:7b").local and not LiteLLMProvider("unigpt/gemma-4-31B-it").local
    ok, why = LiteLLMProvider("unigpt/gemma-4-31B-it").configured()
    assert ok and "local=False" in why
    assert LiteLLMProvider("gibt-es-nicht").configured()[0] is False
    assert LiteLLMProvider("").configured()[0] is False


def test_unknown_model_is_conservative(proxy):
    proxy()
    p = LiteLLMProvider("nicht-in-config")
    assert p.model_info() == {} and not p.supports_vision and not p.local


def test_blind_model_never_receives_images(proxy):
    calls = proxy()
    with pytest.raises(AIUnavailable):
        LiteLLMProvider("unigpt/gpt-oss-120b").generate_json(_req([AIImage(b"png")]))
    assert calls == []


def test_request_cost_and_served_by(proxy):
    calls = proxy(cost="0.00042")
    r = LiteLLMProvider("unigpt/gemma-4-31B-it").generate_json(_req([AIImage(b"png")]))
    assert calls[0]["url"] == "http://localhost:4000/v1/chat/completions"
    assert calls[0]["headers"]["Authorization"] == "Bearer sk-proxy-test"
    assert calls[0]["body"]["model"] == "unigpt/gemma-4-31B-it"
    assert r.data == {"x": 2} and r.cost_usd is None  # credits are not USD
    assert r.usage["proxy_cost"] == 0.00042 and r.usage["proxy_cost_unit"] == "credits"
    assert r.served_by == "unigpt/gemma-4-31B-it @ https://gpt.uni-muenster.de/v1"
    usd = LiteLLMProvider("claude-sonnet-5-5").generate_json(_req())
    assert usd.cost_usd == 0.00042


def test_reasoning_budget_from_model_info(proxy):
    calls = proxy()
    LiteLLMProvider("unigpt/gpt-oss-120b").generate_json(_req())
    assert calls[0]["body"]["max_tokens"] == 6000


def test_budget_exhausted_is_not_retried(proxy):
    calls = proxy(status=422, text='{"error":{"type":"budget_exceeded","message":"Budget has been exceeded"}}')
    with pytest.raises(AIUnavailable, match="budget"):
        LiteLLMProvider("unigpt/gemma-4-31B-it", max_retries=3).generate_json(_req())
    assert len(calls) == 1


def test_gateway_consent_and_totals(proxy, monkeypatch):
    proxy(cost="0.001")
    monkeypatch.setenv("PDFA11Y_LLM_PROVIDER", "litellm")
    monkeypatch.setenv("PDFA11Y_LLM_MODEL", "unigpt/gemma-4-31B-it")
    with pytest.raises(AIUnavailable):  # remote backend behind the proxy -> consent required
        AIGateway(allow_external=False).provider("llm")
    monkeypatch.setenv("PDFA11Y_LLM_MODEL", "ollama/qwen2.5vl:7b")
    gw = AIGateway(allow_external=False)  # local backend: no consent needed
    from pydantic import BaseModel

    class Out(BaseModel):
        x: int
    gw.call("llm", _req(), Out, stage="test")
    assert gw.totals()["proxy_cost_by_unit"] == {"usd": 0.001}
