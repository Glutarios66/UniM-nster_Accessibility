"""OpenAI (GPT) and Google Gemini through their OpenAI-compatible chat-completions endpoints.

Both are remote, commercial services outside the university: document content leaves the machine and the
EU. The gateway therefore requires PDFA11Y_ALLOW_EXTERNAL_AI=true, and every new document class needs the
owner's consent before the first transmission. No model is preset: the model must be named explicitly
(PDFA11Y_LLM_MODEL / PDFA11Y_VLM_MODEL), because model names and prices change often. Costs are not
estimated (``cost_usd`` stays None); check the provider's billing page.
"""

from __future__ import annotations

from pdfa11y.adapters.ai.openai_compat import OpenAICompatibleProvider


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

    def configured(self) -> tuple[bool, str]:
        if not self.model:
            return False, "no model set (PDFA11Y_LLM_MODEL / PDFA11Y_VLM_MODEL)"
        return super().configured()
