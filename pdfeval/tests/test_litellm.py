"""LiteLLM-Proxy-Provider der Bewertung ohne Netz: Modellfakten, Bildschutz, Kosten je Einheit, Budget, Freigabe."""

import httpx
import pytest

from pdfeval.semantic.providers import LiteLLMProvider, ProviderUnavailable, build_provider

INFO = {"data": [
    {"model_name": "unigpt/DeepSeek-V4-Flash", "model_info": {"supports_vision": True, "min_output_tokens": 6000,
                                                              "cost_unit": "credits"}},
    {"model_name": "unigpt/gpt-oss-120b", "model_info": {"supports_vision": False, "cost_unit": "credits"}},
    {"model_name": "ollama/qwen2.5vl:7b", "model_info": {"supports_vision": True, "data_stays_local": True}},
]}
REPLY = '{"score": 3, "rationale": "r", "evidence": "e", "confidence": 0.8}'


class _R:
    def __init__(self, j=None, status=200, text="", headers=None):
        self.status_code, self._j, self.text, self.headers = status, j, text, headers or {}

    def json(self):
        return self._j


@pytest.fixture
def proxy(monkeypatch):
    monkeypatch.setenv("PDFEVAL_LITELLM_KEY", "sk-eval-test")
    calls = []
    monkeypatch.setattr(httpx, "get", lambda url, headers=None, timeout=None: _R(INFO) if url.endswith("/model/info")
                        else _R({"data": [{"id": m["model_name"]} for m in INFO["data"]]}))

    def install(status=200, text=""):
        def post(url, json=None, headers=None, timeout=None):
            calls.append(json)
            if status != 200:
                return _R(status=status, text=text)
            return _R({"model": json["model"], "choices": [{"message": {"content": REPLY}, "finish_reason": "stop"}],
                       "usage": {"prompt_tokens": 100, "completion_tokens": 20}},
                      headers={"x-litellm-response-cost": "0.00012", "x-litellm-model-api-base": "https://gpt.uni-muenster.de/v1"})
        monkeypatch.setattr(httpx, "post", post)
        return calls
    return install


def test_facts_and_local_flag(proxy):
    proxy()
    assert LiteLLMProvider("unigpt/DeepSeek-V4-Flash").vision and not LiteLLMProvider("unigpt/gpt-oss-120b").vision
    assert LiteLLMProvider("ollama/qwen2.5vl:7b").local and not LiteLLMProvider("unigpt/DeepSeek-V4-Flash").local
    assert LiteLLMProvider("unigpt/DeepSeek-V4-Flash").available()[0]
    assert not LiteLLMProvider("fehlt").available()[0]


def test_cost_kept_in_its_unit_and_budget(proxy):
    calls = proxy()
    rep = LiteLLMProvider("unigpt/DeepSeek-V4-Flash").complete("s", "u", [b"png"], 500)
    assert calls[0]["max_tokens"] == 6000 and rep.cost_usd is None
    assert rep.params["proxy_cost"] == 0.00012 and rep.params["proxy_cost_unit"] == "credits"
    assert rep.model == "unigpt/DeepSeek-V4-Flash @ https://gpt.uni-muenster.de/v1"
    with pytest.raises(ProviderUnavailable):
        LiteLLMProvider("unigpt/gpt-oss-120b").complete("s", "u", [b"png"], 500)


def test_budget_exhausted(proxy):
    calls = proxy(status=422, text="Budget has been exceeded for key")
    with pytest.raises(ProviderUnavailable, match="Budget"):
        LiteLLMProvider("unigpt/DeepSeek-V4-Flash", max_retries=3).complete("s", "u", [], 100)
    assert len(calls) == 1


def test_model_required_and_runner_reason(proxy, tmp_path):
    with pytest.raises(ProviderUnavailable):
        build_provider("litellm", None)
    from pdfeval.runner import evaluate
    from pdfeval.validation.builder import build
    p = build({"content": [{"kind": "heading", "level": 1, "text": "1 Titel"}, {"kind": "paragraph", "text": "Text."}]},
              tmp_path / "x.pdf")
    rep = evaluate(p, provider="litellm", model=None, use_verapdf=False)
    assert rep is not None  # kein Absturz; semantische Regeln bleiben nicht entscheidbar
