from __future__ import annotations

import os
from typing import Any, Optional

import httpx

from pdfa11y.adapters.ai.openai_compat import OpenAICompatibleProvider

DEFAULT_BASE_URL = "http://localhost:4000/v1"


class LiteLLMProvider(OpenAICompatibleProvider):
    name = "litellm"
    label = "LiteLLM proxy"
    key_env = "PDFA11Y_LITELLM_KEY"
    url_env = "PDFA11Y_LITELLM_URL"
    default_base_url = DEFAULT_BASE_URL
    json_mode_env = "PDFA11Y_LITELLM_JSON_MODE"

    _info_cache: Optional[dict[str, Any]] = None

    def model_info(self) -> dict[str, Any]:
        """``model_info`` of this model alias from the proxy; ``{}`` if unavailable."""
        if self._info_cache is None:
            info: dict[str, Any] = {}
            if self._key:
                try:
                    r = httpx.get(f"{self.base_url}/model/info", headers=self._headers(), timeout=10)
                    if r.status_code == 200:
                        for m in r.json().get("data", []):
                            if m.get("model_name") == self.model:
                                info = dict(m.get("model_info") or {})
                                break
                except (httpx.HTTPError, ValueError):
                    info = {}
            self._info_cache = info
        return self._info_cache

    @property
    def local(self) -> bool:  # type: ignore[override]
        return self.model_info().get("data_stays_local") is True

    @property
    def supports_vision(self) -> bool:
        return self.model_info().get("supports_vision") is True

    def min_output_tokens(self) -> int:
        try:
            return int(self.model_info().get("min_output_tokens") or 0)
        except (TypeError, ValueError):
            return 0

    def json_mode(self) -> str:
        return (self.opts.get("json_mode") or os.environ.get(self.json_mode_env)
                or self.model_info().get("json_mode") or "json_object")

    def account(self, data: dict, headers: Any, tin: int, tout: int) -> tuple[dict[str, Any], Optional[float]]:
        raw = headers.get("x-litellm-response-cost") if headers else None
        try:
            cost = float(raw) if raw not in (None, "", "None") else None
        except ValueError:
            cost = None
        unit = self.model_info().get("cost_unit") or "usd"
        extra: dict[str, Any] = {"proxy_cost": cost, "proxy_cost_unit": unit,
                                 "proxy_model_id": headers.get("x-litellm-model-id") if headers else None}
        return extra, (cost if unit == "usd" else None)

    def served_by(self, data: dict, headers: Any) -> Optional[str]:
        base = headers.get("x-litellm-model-api-base") if headers else None
        model = data.get("model")
        return f"{model} @ {base}" if base else model

    def configured(self) -> tuple[bool, str]:
        if not self.model:
            return False, "no model alias set (PDFA11Y_*_MODEL = a model_name from deploy/litellm/config.yaml)"
        ok, why = super().configured()
        if not ok:
            return ok, why
        info = self.model_info()
        if not info:
            return True, why + "; no model_info from proxy (treated as external, no images)"
        return True, f"{why}, local={self.local}, cost_unit={info.get('cost_unit', 'usd')}"
