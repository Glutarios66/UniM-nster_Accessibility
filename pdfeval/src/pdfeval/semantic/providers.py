"""Modell-Provider für die GenAI-Evaluation (Anthropic via offiziellem SDK, Ollama lokal, uniGPT, LiteLLM-Proxy)."""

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


class TruncatedReply(ProviderError):
    """Die Antwort wurde bei max_tokens abgeschnitten; ein neuer Versuch braucht mehr Ausgabe-Tokens."""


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


class OpenAICompatibleProvider(Provider):
    """Gemeinsamer Client für OpenAI-kompatible Chat-Completions-Endpunkte (uniGPT, LiteLLM-Proxy).

    Unterklassen legen nur Endpunkt und Modellfakten fest. Strukturierte Ausgabe: ``json_object`` + Schema im
    Prompt + clientseitige Prüfung (parse_reply); ``json_schema`` ließ gemma nach dem ersten String endlos
    Leerraum erzeugen (Live-Test 2026-11-04). Bilder gehen nur an bildfähige Modelle; abgeschnittene oder
    leere Antworten sind Fehler; Budget-Ablehnungen werden nicht wiederholt."""
    name = "openai_compatible"
    label = "OpenAI-kompatibler Endpunkt"
    key_env = ""
    url_env = ""
    default_base_url = ""
    json_mode_env = ""
    api_version = "openai-compatible-1"

    @property
    def base_url(self) -> str:
        return (self.opts.get("base_url") or (os.environ.get(self.url_env) if self.url_env else None)
                or self.default_base_url).rstrip("/")

    @property
    def _key(self) -> Optional[str]:
        return os.environ.get(self.key_env) if self.key_env else None

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}"}

    def min_output_tokens(self) -> int:
        return 0

    def json_mode(self) -> str:
        return self.opts.get("json_mode") or (os.environ.get(self.json_mode_env) if self.json_mode_env else None) \
            or "json_object"

    def account(self, d: dict, headers: Any, tin: int, tout: int) -> tuple[dict[str, Any], Optional[float]]:
        return {}, None

    def served_by(self, d: dict, headers: Any) -> str:
        return d.get("model") or self.model

    def reasoning_effort(self) -> Optional[str]:
        """Optional OpenAI-style ``reasoning_effort`` (low/medium/high); None = not sent (model default).
        Live check 2026-11-10, uniGPT DeepSeek-V4-Flash: "low" halved the reasoning tokens of a test prompt."""
        return self.opts.get("reasoning_effort") or os.environ.get("PDFEVAL_REASONING_EFFORT") or None

    def request_signature(self) -> str:
        sig = {"api": self.api_version, "json_mode": self.json_mode(), "temperature": float(self.opts.get("temperature", 0.0))}
        if self.reasoning_effort():
            sig["reasoning_effort"] = self.reasoning_effort()  # different effort = different cache entry
        return json.dumps(sig, sort_keys=True)

    def available(self) -> tuple[bool, str]:
        if not self._key:
            return False, f"kein {self.key_env} gesetzt"
        try:
            r = httpx.get(f"{self.base_url}/models", headers=self._headers(), timeout=10)
        except httpx.HTTPError as exc:
            return False, f"{self.label} nicht erreichbar ({type(exc).__name__})"
        if r.status_code in (401, 403):
            return False, f"{self.label} lehnt den Schlüssel ab (HTTP {r.status_code})"
        if r.status_code != 200:
            return False, f"{self.label} /models: HTTP {r.status_code}"
        ids = [m.get("id") for m in r.json().get("data", [])]
        if self.model not in ids:
            return False, f"Modell {self.model} bei {self.label} nicht verfügbar ({ids})"
        return True, f"{self.label} {self.model}"

    def complete(self, system: str, user: str, images: list[bytes], max_tokens: int) -> ModelReply:
        if not self._key:
            raise ProviderUnavailable(f"kein {self.key_env} gesetzt")
        if images and not self.vision:
            raise ProviderUnavailable(f"{self.model} verarbeitet keine Bilder; nichts gesendet")
        content: Any = user
        if images:
            content = [{"type": "text", "text": user}] + [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(i).decode()}}
                for i in images]
        max_tokens = max(max_tokens, self.min_output_tokens())
        temp = float(self.opts.get("temperature", 0.0))
        mode = self.json_mode()
        if mode == "json_schema":
            fmt = {"type": "json_schema", "json_schema": {"name": "rubric_score", "strict": True, "schema": RESULT_SCHEMA}}
        else:
            fmt = {"type": "json_object"}
            system = (system + "\n\nGib ausschließlich EIN kompaktes JSON-Objekt aus (kein Markdown, kein zusätzlicher "
                      "Leerraum), das diesem JSON-Schema entspricht: " + json.dumps(RESULT_SCHEMA, separators=(",", ":")))
        body = {"model": self.model, "max_tokens": max_tokens, "temperature": temp,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
                "response_format": fmt}
        if self.reasoning_effort():
            body["reasoning_effort"] = self.reasoning_effort()
        t0 = time.monotonic()
        last = None
        for attempt in range(self.max_retries + 1):
            try:
                r = httpx.post(f"{self.base_url}/chat/completions", json=body, timeout=self.timeout_s,
                               headers=self._headers())
            except httpx.HTTPError as exc:
                last = f"{type(exc).__name__}: {exc}"
                time.sleep(min(2 ** attempt, 20))
                continue
            head = (r.text or "")[:300]
            if r.status_code in (400, 422, 429) and "budget" in head.lower():
                raise ProviderUnavailable(f"{self.label}: Budget erschöpft (HTTP {r.status_code}): {head[:200]}")
            if r.status_code in (401, 403) or "not allowed" in head:
                raise ProviderUnavailable(f"{self.label} HTTP {r.status_code}: {head[:200]}")
            if r.status_code == 429 or r.status_code >= 500:
                last = f"HTTP {r.status_code}: {head[:200]}"
                time.sleep(min(2 ** attempt, 20))
                continue
            if r.status_code != 200:
                raise ProviderError(f"{self.label} HTTP {r.status_code}: {head[:200]}")
            d = r.json()
            headers = getattr(r, "headers", None) or {}
            choice = d["choices"][0]
            text = choice["message"].get("content") or ""
            if choice.get("finish_reason") == "length":
                raise TruncatedReply(f"Antwort bei max_tokens={max_tokens} abgeschnitten (finish_reason=length)")
            t = text.strip()
            if t.startswith("```"):
                t = t.split("\n", 1)[1] if "\n" in t else t[3:]
                text = t[:t.rfind("```")] if "```" in t else t
            if not text.strip():
                raise ProviderError(f"leere Antwort (finish_reason={choice.get('finish_reason')}; Reasoning-Budget erschöpft?)")
            u = d.get("usage") or {}
            tin, tout = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
            extra, cost = self.account(d, headers, tin, tout)
            return ModelReply(text, tin, tout, cost, round(time.monotonic() - t0, 3), self.served_by(d, headers),
                              {"temperature": temp, "max_tokens": max_tokens, "response_format": mode,
                               "reasoning_effort": self.reasoning_effort() or "not sent (model default)",
                               "finish_reason": choice.get("finish_reason"),
                               "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                               **extra})
        raise ProviderError(f"{self.label}-Anfrage fehlgeschlagen: {last}")


def _header_cost(headers: Any) -> Optional[float]:
    raw = headers.get("x-litellm-response-cost") if headers else None
    try:
        return float(raw) if raw not in (None, "", "None") else None
    except ValueError:
        return None


# uniGPT (Universität Münster): OpenAI-kompatible Chat-Completions-API, https://gpt.uni-muenster.de/docs/
# Bildfähigkeit live geprüft (2026-11-04): gpt-oss-120b beschreibt Bilder, die es nicht sieht (Halluzination),
# mistral-small lehnt ab -> Bilder gehen ausschließlich an Modelle dieser Liste.
UNIGPT_VISION_MODELS = {"gemma-4-31B-it", "DeepSeek-V4-Flash", "gemma-3-27b-it"}
UNIGPT_REASONING_MODELS = {"DeepSeek-V4-Flash", "gpt-oss-120b"}  # verbrauchen Tokens für reasoning_content
# Credits je 1 Mio. Tokens (Eingabe, Ausgabe) laut Doku (available-models). uniGPT meldet im Antwort-Header
# selbst einen anderen Wert (Live-Test 2026-11-04: 1,0 je 1 Mio. Tokens für gemma) - beide werden protokolliert.
UNIGPT_CREDITS = {"gemma-4-31B-it": (0.09, 0.16), "DeepSeek-V4-Flash": (0.14, 0.28), "gpt-oss-120b": (0.15, 0.6)}


class UniGPTProvider(OpenAICompatibleProvider):
    """uniGPT der Uni Münster. Entfernter Dienst: Übermittlung nur mit --allow-external (interne Modelle
    verarbeiten laut Doku innerhalb der Universität; externe Modelle wie GPT/Claude/Gemini nicht)."""
    name = "unigpt"
    label = "uniGPT"
    key_env = "UNIGPT_API_KEY"
    url_env = "UNIGPT_BASE_URL"
    default_base_url = "https://gpt.uni-muenster.de/v1"
    json_mode_env = "UNIGPT_JSON_MODE"
    api_version = "unigpt-1"

    @property
    def vision(self) -> bool:
        return self.model in UNIGPT_VISION_MODELS

    def min_output_tokens(self) -> int:
        return 4000 if self.model in UNIGPT_REASONING_MODELS else 0

    def account(self, d: dict, headers: Any, tin: int, tout: int) -> tuple[dict[str, Any], Optional[float]]:
        cr = UNIGPT_CREDITS.get(self.model)
        return {"credits": round(tin / 1e6 * cr[0] + tout / 1e6 * cr[1], 8) if cr else None,
                "unigpt_reported_cost": _header_cost(headers)}, None


class LiteLLMProvider(OpenAICompatibleProvider):
    """LiteLLM-Proxy (deploy/litellm): eine Adresse für alle Modelle, Kosten und Budgets zentral.

    Modellfakten kommen aus ``/model/info`` des Proxys (model_info in deploy/litellm/config.yaml):
    supports_vision, data_stays_local, min_output_tokens, json_mode, cost_unit. Fehlen sie, gilt das Modell
    als extern und nicht bildfähig. ``PDFEVAL_LITELLM_URL`` (Standard http://localhost:4000/v1) und
    ``PDFEVAL_LITELLM_KEY`` (eigener virtueller Schlüssel der Bewertung) konfigurieren den Zugang.
    Kein LiteLLM-Code wird importiert; der Proxy ist ein eigener Prozess."""
    name = "litellm"
    label = "LiteLLM-Proxy"
    key_env = "PDFEVAL_LITELLM_KEY"
    url_env = "PDFEVAL_LITELLM_URL"
    default_base_url = "http://localhost:4000/v1"
    json_mode_env = "PDFEVAL_LITELLM_JSON_MODE"
    api_version = "litellm-proxy-1"

    _info: Optional[dict[str, Any]] = None

    def model_info(self) -> dict[str, Any]:
        if self._info is None:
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
            self._info = info
        return self._info

    @property
    def local(self) -> bool:  # type: ignore[override]
        return self.model_info().get("data_stays_local") is True

    @property
    def vision(self) -> bool:
        return self.model_info().get("supports_vision") is True

    def min_output_tokens(self) -> int:
        try:
            return int(self.model_info().get("min_output_tokens") or 0)
        except (TypeError, ValueError):
            return 0

    def json_mode(self) -> str:
        return (self.opts.get("json_mode") or os.environ.get(self.json_mode_env)
                or self.model_info().get("json_mode") or "json_object")

    def account(self, d: dict, headers: Any, tin: int, tout: int) -> tuple[dict[str, Any], Optional[float]]:
        cost = _header_cost(headers)
        unit = self.model_info().get("cost_unit") or "usd"
        return ({"proxy_cost": cost, "proxy_cost_unit": unit,
                 "proxy_model_id": headers.get("x-litellm-model-id") if headers else None},
                cost if unit == "usd" else None)

    def served_by(self, d: dict, headers: Any) -> str:
        base = headers.get("x-litellm-model-api-base") if headers else None
        m = d.get("model") or self.model
        return f"{m} @ {base}" if base else m


def build_provider(name: Optional[str], model: Optional[str], **opts) -> Optional[Provider]:
    name = (name or os.environ.get("PDFEVAL_PROVIDER") or "").lower()
    model = model or os.environ.get("PDFEVAL_MODEL")
    if name == "anthropic":
        return AnthropicProvider(model or "claude-opus-5-5", **opts)
    if name == "ollama":
        return OllamaProvider(model or "qwen2.5vl:7b", **opts)
    if name == "unigpt":
        return UniGPTProvider(model or "gemma-4-31B-it", **opts)
    if name == "litellm":
        if not model:
            raise ProviderUnavailable("für --provider litellm ist --model nötig (model_name aus deploy/litellm/config.yaml)")
        return LiteLLMProvider(model, **opts)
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
