"""uniGPT-Provider ohne Netz: Bildschutz, Anfrageformat, Fence-Entfernung, abgeschnittene Antworten."""

import json

import httpx
import pytest

from pdfa11y.adapters.ai.base import AIImage, AIOutputInvalid, AIRequest, AIUnavailable
from pdfa11y.adapters.ai.unigpt_provider import UniGPTProvider

SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"], "additionalProperties": False}


def _req(images=()):
    return AIRequest(purpose="t", system="sys", user_text="u", schema=SCHEMA, images=list(images), max_tokens=100)


class _Resp:
    def __init__(self, content, finish="stop", status=200):
        self.status_code, self.text = status, ""
        self._j = {"id": "r1", "model": "gemma-4-31B-it",
                   "choices": [{"message": {"content": content}, "finish_reason": finish}],
                   "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

    def json(self):
        return self._j


@pytest.fixture
def sent(monkeypatch):
    monkeypatch.setenv("UNIGPT_API_KEY", "sk-test")
    monkeypatch.delenv("UNIGPT_JSON_MODE", raising=False)
    calls = []

    def install(content, finish="stop"):
        def fake_post(url, json=None, headers=None, timeout=None):
            calls.append({"url": url, "body": json, "headers": headers})
            return _Resp(content, finish)
        monkeypatch.setattr(httpx, "post", fake_post)
        return calls
    return install


def test_non_vision_model_never_receives_images(sent):
    calls = sent('{"x": 1}')
    with pytest.raises(AIUnavailable):
        UniGPTProvider("gpt-oss-120b").generate_json(_req([AIImage(b"png")]))
    assert calls == []
    assert not UniGPTProvider("gpt-oss-120b").supports_vision and UniGPTProvider("gemma-4-31B-it").supports_vision


def test_request_format_and_fence_stripping(sent):
    calls = sent('```json\n{"x": 3}\n```')
    r = UniGPTProvider("gemma-4-31B-it").generate_json(_req([AIImage(b"png")]))
    assert r.data == {"x": 3} and r.usage["input_tokens"] == 10 and r.cost_usd is None
    body = calls[0]["body"]
    assert calls[0]["url"].endswith("/v1/chat/completions") and calls[0]["headers"]["Authorization"] == "Bearer sk-test"
    assert body["response_format"] == {"type": "json_object"} and json.dumps(SCHEMA, separators=(",", ":")) in body["messages"][0]["content"]
    assert body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_truncated_output_is_invalid_not_parsed(sent):
    sent('{"x": 1' + " \n" * 50, finish="length")
    with pytest.raises(AIOutputInvalid, match="truncated"):
        UniGPTProvider("gemma-4-31B-it").generate_json(_req())


def test_reasoning_model_gets_larger_budget(sent):
    calls = sent('{"x": 1}')
    UniGPTProvider("DeepSeek-V4-Flash").generate_json(_req())
    assert calls[0]["body"]["max_tokens"] >= 6000


def test_missing_key_is_unavailable(monkeypatch):
    monkeypatch.delenv("UNIGPT_API_KEY", raising=False)
    assert UniGPTProvider("gemma-4-31B-it").configured()[0] is False
