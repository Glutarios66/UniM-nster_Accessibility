"""uniGPT (Universität Münster) via its OpenAI-compatible Chat Completions API.

Docs: https://gpt.uni-muenster.de/docs/ - base URL ``https://gpt.uni-muenster.de/v1``,
``Authorization: Bearer $UNIGPT_API_KEY``.

* structured output through ``response_format = json_object`` with the JSON schema in the system prompt and
  client-side validation (``json_schema`` mode made gemma loop on whitespace; ``UNIGPT_JSON_MODE=json_schema``
  restores it);
* vision through ``image_url`` content parts with base64 data URLs, **only** for models
  verified to see images (live check 2026-11-04: ``gpt-oss-120b`` describes images it
  cannot see, ``mistral-small`` refuses) - requests with images to other models fail with
  ``AIUnavailable`` instead of producing hallucinated alt text;
* reasoning models (DeepSeek-V4-Flash, gpt-oss-120b) get a larger token budget, because
  ``reasoning_content`` consumes completion tokens; an empty ``content`` is an error;
* retries with backoff on 429/5xx (the service allows 4 parallel requests per key).

The service is remote: document content leaves the machine, so the gateway requires
``PDFA11Y_ALLOW_EXTERNAL_AI=true``. According to the docs, *internal* models
(gemma, DeepSeek, Qwen, gpt-oss, ...) are processed within the university; external
ones (GPT, Claude, Gemini) are not.  Usage is billed in uniGPT credits, not USD.
"""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any

import httpx

from pdfa11y.adapters.ai.base import AIOutputInvalid, AIProvider, AIRequest, AIResponse, AIUnavailable

DEFAULT_BASE_URL = "https://gpt.uni-muenster.de/v1"
DEFAULT_MODEL = "gemma-4-31B-it"
VISION_MODELS = {"gemma-4-31B-it", "DeepSeek-V4-Flash", "gemma-3-27b-it"}
REASONING_MODELS = {"DeepSeek-V4-Flash", "gpt-oss-120b"}
# credits per 1M tokens (input, output) as published in the uniGPT docs
CREDITS: dict[str, tuple[float, float]] = {"gemma-4-31B-it": (0.09, 0.16), "DeepSeek-V4-Flash": (0.14, 0.28),
                                           "gpt-oss-120b": (0.15, 0.6)}


def _strip_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        t = t[:t.rfind("```")] if "```" in t else t
    return t.strip()


class UniGPTProvider(AIProvider):
    name = "unigpt"
    local = False

    @property
    def base_url(self) -> str:
        return (self.opts.get("base_url") or os.environ.get("UNIGPT_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")

    @property
    def _key(self) -> str | None:
        return os.environ.get("UNIGPT_API_KEY")

    @property
    def supports_vision(self) -> bool:
        return self.model in VISION_MODELS

    def configured(self) -> tuple[bool, str]:
        if not self._key:
            return False, "UNIGPT_API_KEY not set"
        try:
            r = httpx.get(f"{self.base_url}/models", headers={"Authorization": f"Bearer {self._key}"}, timeout=10)
        except httpx.HTTPError as exc:
            return False, f"uniGPT not reachable: {type(exc).__name__}"
        if r.status_code in (401, 403):
            return False, f"uniGPT rejected the key (HTTP {r.status_code})"
        if r.status_code != 200:
            return False, f"uniGPT /models returned HTTP {r.status_code}"
        ids = [m.get("id") for m in r.json().get("data", [])]
        if self.model not in ids:
            return False, f"model '{self.model}' not enabled for this key (available: {ids})"
        return True, f"uniGPT at {self.base_url}, model={self.model}, vision={self.supports_vision}"

    def generate_json(self, req: AIRequest) -> AIResponse:
        if not self._key:
            raise AIUnavailable("UNIGPT_API_KEY not set")
        if req.images and not self.supports_vision:
            raise AIUnavailable(f"uniGPT model {self.model} cannot see images (vision models: {sorted(VISION_MODELS)})")
        content: Any = req.user_text
        if req.images:
            content = [{"type": "text", "text": req.user_text}] + [
                {"type": "image_url", "image_url": {"url": f"data:{im.media_type};base64,"
                                                           + base64.b64encode(im.data).decode("ascii")}}
                for im in req.images]
        max_tokens = max(req.max_tokens, 6000) if self.model in REASONING_MODELS else req.max_tokens
        temperature = float(self.opts.get("temperature", 0.0))
        mode = self.opts.get("json_mode") or os.environ.get("UNIGPT_JSON_MODE", "json_object")
        system = req.system
        if mode == "json_schema":
            fmt = {"type": "json_schema", "json_schema": {"name": req.purpose or "result", "strict": True, "schema": req.schema}}
        else:
            # Default: grammar-guided json_schema makes gemma emit endless whitespace after the first string field
            # (live check 2026-11-04); json_object + schema in the prompt + client-side validation is robust.
            fmt = {"type": "json_object"}
            system = (req.system + "\n\nReturn ONLY one compact JSON object (no markdown, no extra whitespace) "
                      "that validates against this JSON schema: " + json.dumps(req.schema, separators=(",", ":")))
        body = {"model": self.model, "max_tokens": max_tokens, "temperature": temperature,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
                "response_format": fmt}
        headers = {"Authorization": f"Bearer {self._key}"}
        last = None
        t0 = time.monotonic()
        for attempt in range(self.max_retries + 1):
            try:
                r = httpx.post(f"{self.base_url}/chat/completions", json=body, headers=headers, timeout=self.timeout_s)
            except httpx.HTTPError as exc:
                last = f"{type(exc).__name__}: {exc}"
                time.sleep(min(2 ** attempt, 20))
                continue
            if r.status_code in (401, 403) or "not allowed" in r.text[:300]:
                raise AIUnavailable(f"uniGPT HTTP {r.status_code}: {r.text[:200]}")
            if r.status_code == 429 or r.status_code >= 500:
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep(min(2 ** attempt, 20))
                continue
            if r.status_code != 200:
                raise AIUnavailable(f"uniGPT HTTP {r.status_code}: {r.text[:200]}")
            data = r.json()
            break
        else:
            raise AIUnavailable(f"uniGPT request failed after retries: {last}")
        choice = data["choices"][0]
        text = choice["message"].get("content") or ""
        if choice.get("finish_reason") == "length":
            raise AIOutputInvalid(f"output truncated at max_tokens={max_tokens} (finish_reason=length)")
        if not text.strip():
            raise AIOutputInvalid(f"empty content (finish_reason={choice.get('finish_reason')}; reasoning budget exhausted?)")
        text = _strip_fence(text)
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            raise AIOutputInvalid(f"invalid JSON from uniGPT: {exc}") from exc
        u = data.get("usage") or {}
        tin, tout = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
        cr = CREDITS.get(self.model)
        return AIResponse(data=obj, raw_text=text, provider=self.name, model=data.get("model") or self.model,
                          latency_s=round(time.monotonic() - t0, 3),
                          usage={"input_tokens": tin, "output_tokens": tout,
                                 "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                                 "credits": round(tin / 1e6 * cr[0] + tout / 1e6 * cr[1], 8) if cr else None},
                          cost_usd=None, request_id=data.get("id"), stop_reason=choice.get("finish_reason"),
                          params={"temperature": temperature, "max_tokens": max_tokens, "response_format": mode})
