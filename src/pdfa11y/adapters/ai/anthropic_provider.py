"""Anthropic Claude provider (official ``anthropic`` Python SDK).

* structured output through ``output_config.format`` (JSON schema);
* vision through base64 image blocks;
* server-side refusal fallback (``fallbacks="default"``) enabled by default;
* SDK retries (429/5xx/connection) + bounded timeout;
* token usage and estimated cost (USD) from a configurable price table.

Sampling parameters (temperature) are not sent: current models reject them;
determinism is therefore not guaranteed and repeated runs expose variance.
"""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any

from pdfa11y.adapters.ai.base import AIOutputInvalid, AIProvider, AIRefusal, AIRequest, AIResponse, AIUnavailable

# USD per 1M tokens (input, output). Source: Claude API model table (cached 2026-10-06).
PRICES: dict[str, tuple[float, float]] = {
    "claude-fable-5-1": (10.0, 50.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(AIProvider):
    name = "anthropic"
    local = False
    bbox_units = "pixels"  # Claude answers image boxes in pixels of the image (live check 2026-11-08)

    def configured(self) -> tuple[bool, str]:
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False, "anthropic SDK not installed"
        if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_PROFILE"):
            return True, f"credentials from environment; model={self.model}"
        return False, "no Anthropic credentials (set ANTHROPIC_API_KEY)"

    def _client(self):
        import anthropic
        return anthropic.Anthropic(timeout=self.timeout_s, max_retries=self.max_retries)

    def generate_json(self, req: AIRequest) -> AIResponse:
        import anthropic
        ok, why = self.configured()
        if not ok:
            raise AIUnavailable(why)
        content: list[dict[str, Any]] = []
        for im in req.images:
            if im.label:
                content.append({"type": "text", "text": im.label})
            content.append({"type": "image", "source": {"type": "base64", "media_type": im.media_type,
                                                        "data": base64.standard_b64encode(im.data).decode("ascii")}})
        content.append({"type": "text", "text": req.user_text})
        effort = self.opts.get("effort", "medium")
        kwargs: dict[str, Any] = dict(
            model=self.model, max_tokens=req.max_tokens, system=req.system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": req.schema}},
        )
        use_fallback = self.opts.get("fallbacks", True)
        t0 = time.monotonic()
        try:
            client = self._client()
            if use_fallback:
                resp = client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
            else:
                resp = client.messages.create(**kwargs)
        except anthropic.AuthenticationError as exc:
            raise AIUnavailable(f"authentication failed: {exc}") from exc
        except anthropic.PermissionDeniedError as exc:
            raise AIUnavailable(f"permission denied: {exc}") from exc
        except anthropic.NotFoundError as exc:
            raise AIUnavailable(f"model/endpoint not found: {exc}") from exc
        except anthropic.RateLimitError as exc:
            raise AIUnavailable(f"rate limited after {self.max_retries} retries: {exc}") from exc
        except anthropic.BadRequestError as exc:
            raise AIOutputInvalid(f"request rejected: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise AIUnavailable(f"API error {exc.status_code}: {exc}") from exc
        except anthropic.APIConnectionError as exc:
            raise AIUnavailable(f"connection error: {exc}") from exc
        dt = time.monotonic() - t0
        if resp.stop_reason == "refusal":
            raise AIRefusal(f"model declined ({getattr(resp.stop_details, 'category', None)})")
        text = next((b.text for b in resp.content if getattr(b, "type", None) == "text"), "")
        if resp.stop_reason == "max_tokens":
            raise AIOutputInvalid("output truncated at max_tokens")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise AIOutputInvalid(f"invalid JSON: {exc}") from exc
        u = resp.usage
        usage = {"input_tokens": getattr(u, "input_tokens", 0) or 0, "output_tokens": getattr(u, "output_tokens", 0) or 0,
                 "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
                 "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0}
        served = getattr(resp, "model", self.model)
        price = PRICES.get(served) or PRICES.get(self.model)
        cost = None
        if price:
            cost = round((usage["input_tokens"] + usage["cache_creation_input_tokens"] * 1.25 +
                          usage["cache_read_input_tokens"] * 0.1) / 1e6 * price[0] +
                         usage["output_tokens"] / 1e6 * price[1], 6)
        return AIResponse(data=data, raw_text=text, provider=self.name, model=self.model, latency_s=round(dt, 3),
                          usage=usage, cost_usd=cost, request_id=getattr(resp, "_request_id", None),
                          stop_reason=resp.stop_reason, served_by=served,
                          params={"effort": effort, "max_tokens": req.max_tokens, "fallbacks": "default" if use_fallback else None,
                                  "temperature": "not supported by model (not sent)"})
