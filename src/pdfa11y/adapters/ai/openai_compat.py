"""Shared client for OpenAI-compatible Chat Completions endpoints (uniGPT, a LiteLLM proxy, ...).

Subclasses only declare *where* the endpoint is and *what* the model can do; request
building, structured output, retries and response checks live here once:

* structured output through ``response_format = json_object`` with the JSON schema in the
  system prompt and client-side validation (``json_schema`` mode made gemma loop on
  whitespace, live check 2026-11-04); ``json_schema`` can be selected per model;
* images as ``image_url`` content parts with base64 data URLs, **only** when
  :attr:`supports_vision` is true - otherwise :class:`AIUnavailable` is raised before
  anything is sent (no hallucinated alt text from blind models);
* reasoning models get a minimum output budget, because hidden reasoning consumes
  completion tokens; ``finish_reason=length`` and empty content are errors, not data;
* retries with backoff on 429/5xx; budget refusals (LiteLLM: HTTP 422/429 mentioning a
  budget) are *not* retried.
"""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any, Optional

import httpx

from pdfa11y.adapters.ai.base import AIOutputInvalid, AIProvider, AIRequest, AIResponse, AIUnavailable

# availability check (``model_ids``): retries on transient errors and a short cache of successful answers
MODELS_RETRIES = 2
MODELS_BACKOFF_S = 2.0
MODELS_TTL_S = 300.0
_MODELS_CACHE: dict[tuple[str, str], tuple[float, list[str]]] = {}


def strip_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        t = t[:t.rfind("```")] if "```" in t else t
    return t.strip()


class OpenAICompatibleProvider(AIProvider):
    name = "openai_compatible"
    label = "OpenAI-compatible endpoint"
    key_env = ""
    url_env = ""
    default_base_url = ""
    json_mode_env = ""
    local = False

    # --- endpoint -----------------------------------------------------------------------
    @property
    def base_url(self) -> str:
        return (self.opts.get("base_url") or (os.environ.get(self.url_env) if self.url_env else None)
                or self.default_base_url).rstrip("/")

    @property
    def _key(self) -> Optional[str]:
        return os.environ.get(self.key_env) if self.key_env else None

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}"}

    # --- model capabilities (overridden by subclasses) ----------------------------------
    def min_output_tokens(self) -> int:
        return 0

    def sampling_params(self, max_tokens: int) -> dict[str, Any]:
        """Output limit and sampling fields of the request body (some models reject ``max_tokens``/``temperature``)."""
        return {"max_tokens": max_tokens, "temperature": float(self.opts.get("temperature", 0.0))}

    def json_mode(self) -> str:
        return self.opts.get("json_mode") or (os.environ.get(self.json_mode_env) if self.json_mode_env else None) \
            or "json_object"

    def account(self, data: dict, headers: Any, tin: int, tout: int) -> tuple[dict[str, Any], Optional[float]]:
        """Extra usage fields and USD cost for one response."""
        return {}, None

    def served_by(self, data: dict, headers: Any) -> Optional[str]:
        return data.get("model")

    # --- checks -----------------------------------------------------------------------
    def model_ids(self) -> list[str]:
        """Model list of the endpoint. A short outage must not switch a document to the path without GenAI
        (batch of 2026-11-22 13:40: the first 7 of 44 documents lost the LLM, one title got worse): network errors,
        HTTP 429 and 5xx are retried ``MODELS_RETRIES`` times with a growing pause, and a successful answer is reused
        for ``MODELS_TTL_S`` seconds per endpoint and key within one process (router and GenAI steps of a run)."""
        import hashlib
        key = (self.base_url, hashlib.sha256((self._key or "").encode()).hexdigest()[:16])
        hit = _MODELS_CACHE.get(key)
        if hit and time.monotonic() - hit[0] < MODELS_TTL_S:
            return list(hit[1])
        last: Exception = AIUnavailable(f"{self.label} /models not reachable")
        for attempt in range(MODELS_RETRIES + 1):
            if attempt:
                time.sleep(MODELS_BACKOFF_S * attempt)
            try:
                r = httpx.get(f"{self.base_url}/models", headers=self._headers(), timeout=10)
            except httpx.HTTPError as exc:
                last = exc
                continue
            if r.status_code in (401, 403):
                raise AIUnavailable(f"{self.label} rejected the key (HTTP {r.status_code})")
            if r.status_code == 429 or r.status_code >= 500:
                last = AIUnavailable(f"{self.label} /models returned HTTP {r.status_code} "
                                     f"after {attempt + 1} attempts")
                continue
            if r.status_code != 200:
                raise AIUnavailable(f"{self.label} /models returned HTTP {r.status_code}")
            ids = [m.get("id") for m in r.json().get("data", [])]
            _MODELS_CACHE[key] = (time.monotonic(), ids)
            return ids
        raise last

    def configured(self) -> tuple[bool, str]:
        if not self._key:
            return False, f"{self.key_env} not set"
        try:
            ids = self.model_ids()
        except httpx.HTTPError as exc:
            return False, f"{self.label} not reachable at {self.base_url}: {type(exc).__name__}"
        except AIUnavailable as exc:
            return False, str(exc)
        if self.model not in ids:
            return False, f"model '{self.model}' not available at {self.label} (available: {ids})"
        return True, f"{self.label} at {self.base_url}, model={self.model}, vision={self.supports_vision}"

    # --- request ----------------------------------------------------------------------
    def generate_json(self, req: AIRequest) -> AIResponse:
        if not self._key:
            raise AIUnavailable(f"{self.key_env} not set")
        if req.images and not self.supports_vision:
            raise AIUnavailable(f"{self.label} model {self.model} cannot see images; nothing was sent")
        content: Any = req.user_text
        if req.images:
            content = [{"type": "text", "text": req.user_text}] + [
                {"type": "image_url", "image_url": {"url": f"data:{im.media_type};base64,"
                                                           + base64.b64encode(im.data).decode("ascii")}}
                for im in req.images]
        max_tokens = max(req.max_tokens, self.min_output_tokens())
        sampling = self.sampling_params(max_tokens)
        mode = self.json_mode()
        system = req.system
        if mode == "json_schema":
            fmt = {"type": "json_schema", "json_schema": {"name": req.purpose or "result", "strict": True, "schema": req.schema}}
        else:
            fmt = {"type": "json_object"}
            system = (req.system + "\n\nReturn ONLY one compact JSON object (no markdown, no extra whitespace) "
                      "that validates against this JSON schema: " + json.dumps(req.schema, separators=(",", ":")))
        body = {"model": self.model, **sampling,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
                "response_format": fmt}
        last = None
        t0 = time.monotonic()
        for attempt in range(self.max_retries + 1):
            try:
                r = httpx.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers(),
                               timeout=self.timeout_s)
            except httpx.HTTPError as exc:
                last = f"{type(exc).__name__}: {exc}"
                time.sleep(min(2 ** attempt, 20))
                continue
            text_head = (r.text or "")[:300]
            if r.status_code in (422, 429, 400) and "budget" in text_head.lower():
                raise AIUnavailable(f"{self.label}: budget exhausted (HTTP {r.status_code}): {text_head[:200]}")
            if r.status_code in (401, 403) or "not allowed" in text_head:
                raise AIUnavailable(f"{self.label} HTTP {r.status_code}: {text_head[:200]}")
            if r.status_code == 429 or r.status_code >= 500:
                last = f"HTTP {r.status_code}: {text_head[:200]}"
                time.sleep(min(2 ** attempt, 20))
                continue
            if r.status_code in (400, 422) and "response_format" in (r.text or "") and "response_format" in body:
                # some backends behind the gateway (uniGPT: Llama-3.3-70B, mistral-small; 2026-11-05) reject
                # response_format; the schema is in the system prompt and the reply is validated locally anyway
                if mode == "json_schema":
                    body["messages"][0]["content"] = (req.system + "\n\nReturn ONLY one compact JSON object (no markdown) "
                                                      "that validates against this JSON schema: "
                                                      + json.dumps(req.schema, separators=(",", ":")))
                del body["response_format"]
                mode = "none (backend rejected response_format)"
                continue
            if r.status_code != 200:
                raise AIUnavailable(f"{self.label} HTTP {r.status_code}: {text_head[:200]}")
            data = r.json()
            headers = getattr(r, "headers", None) or {}
            break
        else:
            raise AIUnavailable(f"{self.label} request failed after retries: {last}")
        choice = data["choices"][0]
        text = choice["message"].get("content") or ""
        if choice.get("finish_reason") == "length":
            raise AIOutputInvalid(f"output truncated at max_tokens={max_tokens} (finish_reason=length)")
        if not text.strip():
            raise AIOutputInvalid(f"empty content (finish_reason={choice.get('finish_reason')}; reasoning budget exhausted?)")
        text = strip_fence(text)
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            raise AIOutputInvalid(f"invalid JSON from {self.label}: {exc}") from exc
        u = data.get("usage") or {}
        tin, tout = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
        extra, cost = self.account(data, headers, tin, tout)
        return AIResponse(data=obj, raw_text=text, provider=self.name, model=self.model,
                          latency_s=round(time.monotonic() - t0, 3),
                          usage={"input_tokens": tin, "output_tokens": tout,
                                 "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                                 **extra},
                          cost_usd=cost, request_id=data.get("id"), stop_reason=choice.get("finish_reason"),
                          served_by=self.served_by(data, headers),
                          params={"temperature": sampling.get("temperature", "not sent (model default)"),
                                  "max_tokens": max_tokens, "response_format": mode})
