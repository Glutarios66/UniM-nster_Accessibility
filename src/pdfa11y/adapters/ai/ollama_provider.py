"""Local models via Ollama's native REST API (``/api/chat`` with JSON-schema ``format``).

Nothing leaves the machine (provider is ``local``), so external-transmission
consent is not required.  Vision requires a multimodal model (e.g. a Qwen-VL or
Gemma 3 variant pulled into Ollama).
"""

from __future__ import annotations

import base64
import json
import os
import time

import httpx

from pdfa11y.adapters.ai.base import AIOutputInvalid, AIProvider, AIRequest, AIResponse, AIUnavailable


class OllamaProvider(AIProvider):
    name = "ollama"
    local = True

    @property
    def base_url(self) -> str:
        return self.opts.get("base_url") or os.environ.get("PDFA11Y_OLLAMA_URL") or os.environ.get("OLLAMA_HOST") or \
            "http://localhost:11434"

    def configured(self) -> tuple[bool, str]:
        url = self.base_url if self.base_url.startswith("http") else f"http://{self.base_url}"
        try:
            r = httpx.get(f"{url}/api/tags", timeout=3)
            r.raise_for_status()
            models = [m.get("name") for m in r.json().get("models", [])]
        except (httpx.HTTPError, ValueError) as exc:
            return False, f"Ollama not reachable at {url}: {type(exc).__name__}"
        if self.model not in models and f"{self.model}:latest" not in models:
            return False, f"model '{self.model}' not pulled in Ollama (available: {models[:8]})"
        return True, f"Ollama at {url}, model={self.model}"

    def generate_json(self, req: AIRequest) -> AIResponse:
        ok, why = self.configured()
        if not ok:
            raise AIUnavailable(why)
        url = self.base_url if self.base_url.startswith("http") else f"http://{self.base_url}"
        msg: dict = {"role": "user", "content": req.user_text}
        if req.images:
            msg["images"] = [base64.b64encode(im.data).decode("ascii") for im in req.images]
        temperature = float(self.opts.get("temperature", 0.0))
        body = {"model": self.model, "stream": False, "format": req.schema,
                "messages": [{"role": "system", "content": req.system}, msg],
                "options": {"temperature": temperature, "num_predict": req.max_tokens}}
        last = None
        t0 = time.monotonic()
        for attempt in range(self.max_retries + 1):
            try:
                r = httpx.post(f"{url}/api/chat", json=body, timeout=self.timeout_s)
                if r.status_code >= 500 or r.status_code == 429:
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    time.sleep(min(2 ** attempt, 20))
                    continue
                r.raise_for_status()
                data = r.json()
                break
            except httpx.TimeoutException as exc:
                last = f"timeout: {exc}"
            except httpx.HTTPError as exc:
                last = f"{type(exc).__name__}: {exc}"
                time.sleep(min(2 ** attempt, 20))
        else:
            raise AIUnavailable(f"Ollama request failed after retries: {last}")
        dt = time.monotonic() - t0
        text = data.get("message", {}).get("content", "")
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            raise AIOutputInvalid(f"invalid JSON from local model: {exc}") from exc
        usage = {"input_tokens": data.get("prompt_eval_count", 0), "output_tokens": data.get("eval_count", 0)}
        return AIResponse(data=obj, raw_text=text, provider=self.name, model=self.model, latency_s=round(dt, 3),
                          usage=usage, cost_usd=0.0, stop_reason=data.get("done_reason"),
                          params={"temperature": temperature, "num_predict": req.max_tokens})
