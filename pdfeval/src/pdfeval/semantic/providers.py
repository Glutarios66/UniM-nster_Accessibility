"""Modell-Provider für die GenAI-Evaluation (Anthropic via offiziellem SDK, Ollama lokal)."""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

# USD je 1 Mio. Tokens (Eingabe, Ausgabe); Stand der Claude-API-Modelltabelle 2026-10.
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50),
          "claude-fable-5-1": (10.0, 50.0), "claude-opus-5": (5.0, 25.0)}
RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer", "enum": [0, 1, 2, 3, 4]},
        "rationale": {"type": "string"},
        "evidence": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["score", "rationale", "evidence", "confidence"],
    "additionalProperties": False,
}


class ProviderError(RuntimeError):
    pass


class ProviderUnavailable(ProviderError):
    pass


@dataclass
class ModelReply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Optional[float] = None
    latency_s: float = 0.0
    model: str = ""
    params: dict[str, Any] = field(default_factory=dict)


class Provider:
    name = "base"
    local = False

    def __init__(self, model: str, timeout_s: float = 120.0, max_retries: int = 3, **opts):
        self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.opts = opts

    @property
    def vision(self) -> bool:
        """Kann das Modell Bilder auswerten? Items mit Bildern gehen sonst nicht an das Modell."""
        return True

    def available(self) -> tuple[bool, str]:
        raise NotImplementedError

    def complete(self, system: str, user: str, images: list[bytes], max_tokens: int) -> ModelReply:
        raise NotImplementedError

    def request_signature(self) -> str:
        """Alles, was die Anfrage außer Modell und Prompt beeinflusst – Teil des Cache-Schlüssels."""
        return json.dumps({k: v for k, v in sorted(self.opts.items())}, sort_keys=True, default=str)

    def describe(self) -> dict[str, Any]:
        return {"provider": self.name, "model": self.model, "local": self.local, **{k: v for k, v in self.opts.items()}}


class AnthropicProvider(Provider):
    name = "anthropic"

    def available(self) -> tuple[bool, str]:
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False, "anthropic SDK nicht installiert"
        if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            return True, f"Anthropic {self.model}"
        return False, "kein ANTHROPIC_API_KEY gesetzt"

    def complete(self, system: str, user: str, images: list[bytes], max_tokens: int) -> ModelReply:
        import anthropic
        ok, why = self.available()
        if not ok:
            raise ProviderUnavailable(why)
        content: list[dict] = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                             "data": base64.standard_b64encode(im).decode()}} for im in images]
        content.append({"type": "text", "text": user})
        effort = self.opts.get("effort", "medium")
        t0 = time.monotonic()
        try:
            client = anthropic.Anthropic(timeout=self.timeout_s, max_retries=self.max_retries)
            resp = client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", model=self.model, max_tokens=max_tokens,
                system=system, messages=[{"role": "user", "content": content}],
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": RESULT_SCHEMA}})
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.NotFoundError) as exc:
            raise ProviderUnavailable(str(exc)) from exc
        except anthropic.APIError as exc:
            raise ProviderError(f"{type(exc).__name__}: {exc}") from exc
        if resp.stop_reason == "refusal":
            raise ProviderError("Modell hat die Bewertung abgelehnt (refusal)")
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
        u = resp.usage
        tin, tout = getattr(u, "input_tokens", 0) or 0, getattr(u, "output_tokens", 0) or 0
        price = PRICES.get(getattr(resp, "model", self.model)) or PRICES.get(self.model)
        cost = round(tin / 1e6 * price[0] + tout / 1e6 * price[1], 6) if price else None
        return ModelReply(text, tin, tout, cost, round(time.monotonic() - t0, 3), getattr(resp, "model", self.model),
                          {"effort": effort, "max_tokens": max_tokens, "temperature": "nicht unterstützt (nicht gesendet)",
                           "fallbacks": "default"})


class OllamaProvider(Provider):
    name = "ollama"
    local = True

    @property
    def url(self) -> str:
        u = self.opts.get("base_url") or os.environ.get("OLLAMA_HOST") or "http://localhost:11434"
        return u if u.startswith("http") else f"http://{u}"

    def available(self) -> tuple[bool, str]:
        try:
            r = httpx.get(f"{self.url}/api/tags", timeout=3)
            names = [m.get("name") for m in r.json().get("models", [])]
        except (httpx.HTTPError, ValueError) as exc:
            return False, f"Ollama nicht erreichbar ({type(exc).__name__})"
        if self.model not in names and f"{self.model}:latest" not in names:
            return False, f"Modell {self.model} nicht vorhanden ({names[:5]})"
        return True, f"Ollama {self.model}"

    def complete(self, system: str, user: str, images: list[bytes], max_tokens: int) -> ModelReply:
        ok, why = self.available()
        if not ok:
            raise ProviderUnavailable(why)
        temp = float(self.opts.get("temperature", 0.0))
        msg: dict[str, Any] = {"role": "user", "content": user}
        if images:
            msg["images"] = [base64.b64encode(i).decode() for i in images]
        body = {"model": self.model, "stream": False, "format": RESULT_SCHEMA, "options": {"temperature": temp, "num_predict": max_tokens,
                "seed": int(self.opts.get("seed", 0))}, "messages": [{"role": "system", "content": system}, msg]}
        t0 = time.monotonic()
        last = None
        for attempt in range(self.max_retries + 1):
            try:
                r = httpx.post(f"{self.url}/api/chat", json=body, timeout=self.timeout_s)
                r.raise_for_status()
                d = r.json()
                return ModelReply(d.get("message", {}).get("content", ""), d.get("prompt_eval_count", 0), d.get("eval_count", 0), 0.0,
                                  round(time.monotonic() - t0, 3), self.model, {"temperature": temp, "seed": body["options"]["seed"]})
            except (httpx.HTTPError, ValueError) as exc:
                last = exc
                time.sleep(min(2 ** attempt, 10))
        raise ProviderError(f"Ollama-Anfrage fehlgeschlagen: {last}")


# uniGPT (Universität Münster): OpenAI-kompatible Chat-Completions-API, https://gpt.uni-muenster.de/docs/
# Bildfähigkeit live geprüft (2026-11-04): gpt-oss-120b beschreibt Bilder, die es nicht sieht (Halluzination),
# mistral-small lehnt ab -> Bilder gehen ausschließlich an Modelle dieser Liste.
UNIGPT_VISION_MODELS = {"gemma-4-31B-it", "DeepSeek-V4-Flash", "gemma-3-27b-it"}
UNIGPT_REASONING_MODELS = {"DeepSeek-V4-Flash", "gpt-oss-120b"}  # verbrauchen Tokens für reasoning_content
# Interne Verrechnung laut Doku: Credits je 1 Mio. Tokens (Eingabe, Ausgabe) – keine USD-Preise
UNIGPT_CREDITS = {"gemma-4-31B-it": (0.09, 0.16), "DeepSeek-V4-Flash": (0.14, 0.28), "gpt-oss-120b": (0.15, 0.6)}


class UniGPTProvider(Provider):
    """uniGPT der Uni Münster. Entfernter Dienst: Übermittlung nur mit --allow-external (interne Modelle
    verarbeiten laut Doku innerhalb der Universität; externe Modelle wie GPT/Claude/Gemini nicht)."""
    name = "unigpt"

    @property
    def base_url(self) -> str:
        return (self.opts.get("base_url") or os.environ.get("UNIGPT_BASE_URL") or "https://gpt.uni-muenster.de/v1").rstrip("/")

    @property
    def _key(self) -> Optional[str]:
        return os.environ.get("UNIGPT_API_KEY")

    @property
    def vision(self) -> bool:
        return self.model in UNIGPT_VISION_MODELS

    def request_signature(self) -> str:
        return json.dumps({"api": "unigpt-1", "json_mode": self.opts.get("json_mode") or os.environ.get("UNIGPT_JSON_MODE", "json_object"),
                           "temperature": float(self.opts.get("temperature", 0.0))}, sort_keys=True)

    def available(self) -> tuple[bool, str]:
        if not self._key:
            return False, "kein UNIGPT_API_KEY gesetzt"
        try:
            r = httpx.get(f"{self.base_url}/models", headers={"Authorization": f"Bearer {self._key}"}, timeout=10)
        except httpx.HTTPError as exc:
            return False, f"uniGPT nicht erreichbar ({type(exc).__name__})"
        if r.status_code in (401, 403):
            return False, f"uniGPT lehnt den Schlüssel ab (HTTP {r.status_code})"
        if r.status_code != 200:
            return False, f"uniGPT /models: HTTP {r.status_code}"
        ids = [m.get("id") for m in r.json().get("data", [])]
        if self.model not in ids:
            return False, f"Modell {self.model} für diesen Schlüssel nicht freigegeben ({ids})"
        return True, f"uniGPT {self.model}"

    def complete(self, system: str, user: str, images: list[bytes], max_tokens: int) -> ModelReply:
        if not self._key:
            raise ProviderUnavailable("kein UNIGPT_API_KEY gesetzt")
        if images and self.model not in UNIGPT_VISION_MODELS:
            raise ProviderUnavailable(f"{self.model} verarbeitet keine Bilder (bildfähig: {sorted(UNIGPT_VISION_MODELS)})")
        content: Any = user
        if images:
            content = [{"type": "text", "text": user}] + [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(i).decode()}} for i in images]
        if self.model in UNIGPT_REASONING_MODELS:
            max_tokens = max(max_tokens, 4000)
        temp = float(self.opts.get("temperature", 0.0))
        mode = self.opts.get("json_mode") or os.environ.get("UNIGPT_JSON_MODE", "json_object")
        if mode == "json_schema":
            fmt = {"type": "json_schema", "json_schema": {"name": "rubric_score", "strict": True, "schema": RESULT_SCHEMA}}
        else:
            # json_schema-Modus ließ gemma nach dem ersten String endlos Leerraum erzeugen (Live-Test 2026-11-04);
            # json_object + Schema im Prompt + clientseitige Prüfung (parse_reply) ist robust.
            fmt = {"type": "json_object"}
            system = (system + "\n\nGib ausschließlich EIN kompaktes JSON-Objekt aus (kein Markdown, kein zusätzlicher "
                      "Leerraum), das diesem JSON-Schema entspricht: " + json.dumps(RESULT_SCHEMA, separators=(",", ":")))
        body = {"model": self.model, "max_tokens": max_tokens, "temperature": temp,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
                "response_format": fmt}
        t0 = time.monotonic()
        last = None
        for attempt in range(self.max_retries + 1):
            try:
                r = httpx.post(f"{self.base_url}/chat/completions", json=body, timeout=self.timeout_s,
                               headers={"Authorization": f"Bearer {self._key}"})
            except httpx.HTTPError as exc:
                last = f"{type(exc).__name__}: {exc}"
                time.sleep(min(2 ** attempt, 20))
                continue
            if r.status_code in (401, 403) or "not allowed" in r.text[:300]:
                raise ProviderUnavailable(f"uniGPT HTTP {r.status_code}: {r.text[:200]}")
            if r.status_code == 429 or r.status_code >= 500:  # 4 parallele Anfragen je Schlüssel
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep(min(2 ** attempt, 20))
                continue
            if r.status_code != 200:
                raise ProviderError(f"uniGPT HTTP {r.status_code}: {r.text[:200]}")
            d = r.json()
            choice = d["choices"][0]
            text = choice["message"].get("content") or ""
            if choice.get("finish_reason") == "length":
                raise ProviderError(f"Antwort bei max_tokens={max_tokens} abgeschnitten (finish_reason=length)")
            t = text.strip()
            if t.startswith("```"):
                t = t.split("\n", 1)[1] if "\n" in t else t[3:]
                text = t[:t.rfind("```")] if "```" in t else t
            if not text.strip():
                raise ProviderError(f"leere Antwort (finish_reason={choice.get('finish_reason')}; Reasoning-Budget erschöpft?)")
            u = d.get("usage") or {}
            tin, tout = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
            cr = UNIGPT_CREDITS.get(self.model)
            return ModelReply(text, tin, tout, None, round(time.monotonic() - t0, 3), d.get("model") or self.model,
                              {"temperature": temp, "max_tokens": max_tokens, "response_format": mode,
                               "finish_reason": choice.get("finish_reason"),
                               "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                               "credits": round(tin / 1e6 * cr[0] + tout / 1e6 * cr[1], 8) if cr else None})
        raise ProviderError(f"uniGPT-Anfrage fehlgeschlagen: {last}")


def build_provider(name: Optional[str], model: Optional[str], **opts) -> Optional[Provider]:
    name = (name or os.environ.get("PDFEVAL_PROVIDER") or "").lower()
    model = model or os.environ.get("PDFEVAL_MODEL")
    if name == "anthropic":
        return AnthropicProvider(model or "claude-opus-5-5", **opts)
    if name == "ollama":
        return OllamaProvider(model or "qwen2.5vl:7b", **opts)
    if name == "unigpt":
        return UniGPTProvider(model or "gemma-4-31B-it", **opts)
    return None


def parse_reply(text: str) -> dict[str, Any]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Antwort ist kein Objekt")
    score = data.get("score")
    if not isinstance(score, int) or isinstance(score, bool) or score not in (0, 1, 2, 3, 4):
        raise ValueError(f"ungültiger score {score!r}")
    conf = data.get("confidence")
    if not isinstance(conf, (int, float)) or not 0 <= float(conf) <= 1:
        raise ValueError(f"ungültige confidence {conf!r}")
    for k in ("rationale", "evidence"):
        if not isinstance(data.get(k), str):
            raise ValueError(f"{k} fehlt")
    return {"score": score, "rationale": data["rationale"][:1500], "evidence": data["evidence"][:800], "confidence": float(conf)}
