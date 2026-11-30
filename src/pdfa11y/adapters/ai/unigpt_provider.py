from __future__ import annotations

from typing import Any, Optional

from pdfa11y.adapters.ai.openai_compat import OpenAICompatibleProvider, strip_fence as _strip_fence  # noqa: F401

DEFAULT_BASE_URL = "https://gpt.uni-muenster.de/v1"
DEFAULT_MODEL = "gemma-4-31B-it"
VISION_MODELS = {"gemma-4-31B-it", "DeepSeek-V4-Flash", "gemma-3-27b-it"}
REASONING_MODELS = {"DeepSeek-V4-Flash", "gpt-oss-120b"}
# credits per 1M tokens (input, output) as published in the uniGPT docs (available-models page);
# uniGPT's own response header reports a different figure, see reported_cost()
CREDITS: dict[str, tuple[float, float]] = {"gemma-4-31B-it": (0.09, 0.16), "DeepSeek-V4-Flash": (0.14, 0.28),
                                           "gpt-oss-120b": (0.15, 0.6)}


class UniGPTProvider(OpenAICompatibleProvider):
    name = "unigpt"
    label = "uniGPT"
    key_env = "UNIGPT_API_KEY"
    url_env = "UNIGPT_BASE_URL"
    default_base_url = DEFAULT_BASE_URL
    json_mode_env = "UNIGPT_JSON_MODE"
    local = False

    @property
    def supports_vision(self) -> bool:
        return self.model in VISION_MODELS

    def min_output_tokens(self) -> int:
        return 6000 if self.model in REASONING_MODELS else 0

    def account(self, data: dict, headers: Any, tin: int, tout: int) -> tuple[dict[str, Any], Optional[float]]:
        cr = CREDITS.get(self.model)
        return {"credits": round(tin / 1e6 * cr[0] + tout / 1e6 * cr[1], 8) if cr else None,
                "unigpt_reported_cost": reported_cost(headers)}, None


def reported_cost(headers: Any) -> Optional[float]:
    """Cost uniGPT reports itself (``x-litellm-response-cost``). It follows the per-token balance, not the credit
    table of the docs; both are recorded, neither is converted.
    """
    raw = headers.get("x-litellm-response-cost") if headers else None
    try:
        return float(raw) if raw not in (None, "", "None") else None
    except ValueError:
        return None
