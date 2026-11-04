"""uniGPT-Provider (pdfeval) ohne Netz: Bildschutz, JSON-Modus, abgeschnittene Antworten, Engine-Verhalten."""

import httpx
import pytest

from pdfeval.semantic.providers import ProviderError, ProviderUnavailable, UniGPTProvider, parse_reply


class _Resp:
    def __init__(self, content, finish="stop"):
        self.status_code, self.text = 200, ""
        self._j = {"model": "gemma-4-31B-it", "choices": [{"message": {"content": content}, "finish_reason": finish}],
                   "usage": {"prompt_tokens": 7, "completion_tokens": 3}}

    def json(self):
        return self._j


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv("UNIGPT_API_KEY", "sk-test")
    monkeypatch.delenv("UNIGPT_JSON_MODE", raising=False)
    calls = []

    def install(content, finish="stop"):
        monkeypatch.setattr(httpx, "post", lambda url, json=None, headers=None, timeout=None:
                            (calls.append(json), _Resp(content, finish))[1])
        return calls
    return install


GOOD = '{"score": 3, "rationale": "r", "evidence": "e", "confidence": 0.8}'


def test_reply_valid_and_credits(fake):
    calls = fake("```json\n" + GOOD + "\n```")
    rep = UniGPTProvider("gemma-4-31B-it").complete("sys", "user", [b"png"], 500)
    assert parse_reply(rep.text)["score"] == 3 and rep.cost_usd is None and rep.params["credits"] > 0
    assert calls[0]["response_format"] == {"type": "json_object"} and '"score"' in calls[0]["messages"][0]["content"]


def test_vision_guard(fake):
    calls = fake(GOOD)
    with pytest.raises(ProviderUnavailable):
        UniGPTProvider("mistral-small").complete("s", "u", [b"png"], 100)
    assert calls == [] and UniGPTProvider("mistral-small").vision is False


def test_truncated_is_error(fake):
    fake('{"score": 3', finish="length")
    with pytest.raises(ProviderError, match="abgeschnitten"):
        UniGPTProvider("gemma-4-31B-it").complete("s", "u", [], 100)


def test_engine_skips_image_items_for_text_only_model(fake, tmp_path):
    from pdfeval.semantic.engine import SemanticEngine
    from pdfeval.semantic.inputs import Item
    from pdfeval.catalog import load_scoring
    fake(GOOD)
    cfg = load_scoring()
    eng = SemanticEngine(UniGPTProvider("gpt-oss-120b"), {**cfg.semantic, "pass_threshold": 0.75}, tmp_path, 1)

    class R:  # minimale Regel
        rule_id, version = "X-S1", "1"
    res = eng._item(R, Item("i1", 0, None, "daten", [b"png"], "ctx"))
    assert res.status == "inconclusive" and "keine Bilder" in res.reason
