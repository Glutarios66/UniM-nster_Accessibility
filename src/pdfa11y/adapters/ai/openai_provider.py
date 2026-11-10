"""OpenAI (GPT) and Google Gemini through their OpenAI-compatible chat-completions endpoints.

Both are remote, commercial services outside the university: document content leaves the machine and the
EU. The gateway therefore requires PDFA11Y_ALLOW_EXTERNAL_AI=true, and every new document class needs the
owner's consent before the first transmission. No model is preset: the model must be named explicitly
(PDFA11Y_LLM_MODEL / PDFA11Y_VLM_MODEL), because model names and prices change often. Costs are not
estimated (``cost_usd`` stays None); check the provider's billing page.

Request differences found in the live check of 2026-11-08:

* OpenAI reasoning models (``gpt-5*``, ``o1``/``o3``/``o4``) reject ``max_tokens`` (they need
  ``max_completion_tokens``) and any ``temperature`` other than the default; hidden reasoning counts as
  output, so they get a larger minimum output budget.
* Gemini's OpenAI-compatible ``/models`` lists ids as ``models/<id>``; the prefix is removed before the
  model check. Gemini 3 models are sent without ``temperature`` (model default) and with a larger output
  budget, because thinking tokens count against it.
"""

from __future__ import annotations

from typing import Any

from pdfa11y.adapters.ai.openai_compat import OpenAICompatibleProvider

REASONING_OUTPUT_TOKENS = 16000


class OpenAIProvider(OpenAICompatibleProvider):
    name = "openai"
    label = "OpenAI"
    key_env = "OPENAI_API_KEY"
    url_env = "OPENAI_BASE_URL"
    default_base_url = "https://api.openai.com/v1"
    json_mode_env = "OPENAI_JSON_MODE"
    local = False

    @property
    def supports_vision(self) -> bool:
        return True

    @property
    def reasoning(self) -> bool:
        return (self.model or "").startswith(("gpt-5", "o1", "o3", "o4"))

    def min_output_tokens(self) -> int:
        return REASONING_OUTPUT_TOKENS if self.reasoning else 0

    def sampling_params(self, max_tokens: int) -> dict[str, Any]:
        if self.reasoning:
            return {"max_completion_tokens": max_tokens}
        return {"max_completion_tokens": max_tokens, "temperature": float(self.opts.get("temperature", 0.0))}

    def configured(self) -> tuple[bool, str]:
        if not self.model:
            return False, "no model set (PDFA11Y_LLM_MODEL / PDFA11Y_VLM_MODEL)"
        return super().configured()


class GeminiProvider(OpenAICompatibleProvider):
    name = "gemini"
    label = "Google Gemini"
    key_env = "GEMINI_API_KEY"
    url_env = "GEMINI_BASE_URL"
    default_base_url = "https://generativelanguage.googleapis.com/v1beta/openai"
    json_mode_env = "GEMINI_JSON_MODE"
    local = False

    @property
    def supports_vision(self) -> bool:
        return True

    @property
    def thinking(self) -> bool:
        return (self.model or "").startswith(("gemini-2.5", "gemini-3"))

    def model_ids(self) -> list[str]:
        return [i.split("/", 1)[1] if i and i.startswith("models/") else i for i in super().model_ids()]

    def min_output_tokens(self) -> int:
        return REASONING_OUTPUT_TOKENS if self.thinking else 0

    def sampling_params(self, max_tokens: int) -> dict[str, Any]:
        if (self.model or "").startswith("gemini-3"):
            return {"max_tokens": max_tokens}
        return super().sampling_params(max_tokens)

    def configured(self) -> tuple[bool, str]:
        if not self.model:
            return False, "no model set (PDFA11Y_LLM_MODEL / PDFA11Y_VLM_MODEL)"
        return super().configured()
