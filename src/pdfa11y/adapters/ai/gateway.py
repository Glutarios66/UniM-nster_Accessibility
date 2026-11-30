from __future__ import annotations

import logging
import os
import threading
from typing import Any, Optional, TypeVar

from pydantic import BaseModel, ValidationError

from pdfa11y.adapters.ai.base import AIBudgetExceeded, AIError, AIOutputInvalid, AIProvider, AIRequest, AIResponse, AIUnavailable
from pdfa11y.ir.models import utcnow

log = logging.getLogger("pdfa11y.ai")
T = TypeVar("T", bound=BaseModel)

ROLE_ENV = {
    "llm": ("PDFA11Y_LLM_PROVIDER", "PDFA11Y_LLM_MODEL", "PDFA11Y_LLM_EFFORT"),
    "vlm": ("PDFA11Y_VLM_PROVIDER", "PDFA11Y_VLM_MODEL", "PDFA11Y_VLM_EFFORT"),
}


def _role_config(role: str) -> dict[str, Any]:
    penv, menv, eenv = ROLE_ENV[role]
    provider = os.environ.get(penv)
    if provider is None and role in ("llm", "vlm"):
        # convenience default: Anthropic if credentials exist; evaluators must be configured explicitly
        provider = "anthropic" if os.environ.get("ANTHROPIC_API_KEY") else "none"
    provider = (provider or "none").lower()
    model = os.environ.get(menv)
    if not model:
        model = {"anthropic": "claude-opus-5-5", "ollama": os.environ.get("PDFA11Y_OLLAMA_MODEL", "qwen2.5vl:3b"),
                 "unigpt": "gemma-4-31B-it"}.get(provider, "")
    return {"provider": provider, "model": model, "effort": os.environ.get(eenv, "medium"),
            "timeout_s": float(os.environ.get("PDFA11Y_AI_TIMEOUT_S", "120")),
            "max_retries": int(os.environ.get("PDFA11Y_AI_MAX_RETRIES", "3"))}


# providers for which REST API clients may send their own key (X-AI-Key): key variable and default model.
# Only the remediation roles use it; the evaluator keeps the server configuration.
BYOK_PROVIDERS = {"openai": ("OPENAI_API_KEY", "gpt-5.5"), "anthropic": ("ANTHROPIC_API_KEY", "claude-opus-5-5"),
                  "gemini": ("GEMINI_API_KEY", "gemini-3.5-flash")}


def byok_env(provider: str, model: Optional[str], key: str) -> dict[str, str]:
    """Environment overrides that make the remediation roles of one run use the user's provider and key."""
    key_env, default = BYOK_PROVIDERS[provider]
    m = model or default
    return {"PDFA11Y_LLM_PROVIDER": provider, "PDFA11Y_LLM_MODEL": m,
            "PDFA11Y_VLM_PROVIDER": provider, "PDFA11Y_VLM_MODEL": m, key_env: key}


def build_provider(role: str) -> Optional[AIProvider]:
    cfg = _role_config(role)
    if cfg["provider"] == "anthropic":
        from pdfa11y.adapters.ai.anthropic_provider import AnthropicProvider
        return AnthropicProvider(cfg["model"], cfg["timeout_s"], cfg["max_retries"], effort=cfg["effort"])
    if cfg["provider"] == "ollama":
        from pdfa11y.adapters.ai.ollama_provider import OllamaProvider
        return OllamaProvider(cfg["model"], cfg["timeout_s"], cfg["max_retries"])
    if cfg["provider"] == "unigpt":
        from pdfa11y.adapters.ai.unigpt_provider import UniGPTProvider
        return UniGPTProvider(cfg["model"], cfg["timeout_s"], cfg["max_retries"])
    if cfg["provider"] == "litellm":
        from pdfa11y.adapters.ai.litellm_provider import LiteLLMProvider
        return LiteLLMProvider(cfg["model"], cfg["timeout_s"], cfg["max_retries"])
    if cfg["provider"] in ("openai", "gpt"):
        from pdfa11y.adapters.ai.openai_provider import OpenAIProvider
        return OpenAIProvider(cfg["model"], cfg["timeout_s"], cfg["max_retries"])
    if cfg["provider"] == "gemini":
        from pdfa11y.adapters.ai.openai_provider import GeminiProvider
        return GeminiProvider(cfg["model"], cfg["timeout_s"], cfg["max_retries"])
    return None


def provider_status(role: str) -> dict[str, Any]:
    from pdfa11y.infrastructure.settings import get_settings
    cfg = _role_config(role)
    prov = build_provider(role)
    if prov is None:
        return {"available": False, "provider": cfg["provider"], "model": None, "local": False,
                "detail": f"no provider configured for role '{role}' ({ROLE_ENV[role][0]})"}
    ok, why = prov.configured()
    if ok and role == "vlm" and not prov.supports_vision:
        ok, why = False, f"{why}; model cannot see images, unusable for role '{role}'"
    allowed = prov.local or get_settings().allow_external_ai
    detail = why if allowed else f"{why}; external transmission disabled (set PDFA11Y_ALLOW_EXTERNAL_AI=true)"
    return {"available": bool(ok and allowed), "configured": ok, "transmission_allowed": allowed,
            "provider": prov.name, "model": prov.model, "local": prov.local, "detail": detail}


def _add_usage(a: dict, b: dict) -> dict:
    """Sum the numeric usage fields of two attempts; other fields (units, model ids) come from the later one."""
    out = dict(b)
    for k, v in a.items():
        w = b.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and (w is None or
                                                                         (isinstance(w, (int, float)) and not isinstance(w, bool))):
            out[k] = v + (w or 0)
        elif k not in out:
            out[k] = v
    return out


class AIGateway:
    """Per-run gateway; collects a ledger of calls (no document content)."""

    def __init__(self, allow_external: bool):
        self.allow_external = allow_external
        self.ledger: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._providers: dict[str, Optional[AIProvider]] = {}

    def provider(self, role: str) -> AIProvider:
        if role not in self._providers:
            self._providers[role] = build_provider(role)
        p = self._providers[role]
        if p is None:
            raise AIUnavailable(f"no provider configured for role '{role}'")
        if not p.local and not self.allow_external:
            raise AIUnavailable(f"provider {p.name} is remote and external transmission is not allowed")
        return p

    def describe(self, role: str) -> dict[str, Any]:
        return provider_status(role)

    def spent(self) -> dict[str, float]:
        """Spend of this run. Credits count the higher of the two uniGPT figures (docs table vs. header)."""
        credits = usd = 0.0
        for e in self.ledger:
            u = e.get("usage") or {}
            credits += max(u.get("credits") or 0, u.get("unigpt_reported_cost") or 0)
            if (u.get("proxy_cost_unit") or "") == "credits":
                credits += u.get("proxy_cost") or 0
            usd += e.get("cost_usd") or 0
        return {"credits": credits, "usd": usd}

    def _check_budget(self, pending: Optional[dict] = None) -> None:
        caps = {"credits": os.environ.get("PDFA11Y_MAX_CREDITS"), "usd": os.environ.get("PDFA11Y_MAX_COST_USD")}
        spent = self.spent()
        if pending:
            u = pending.get("usage") or {}
            spent["credits"] += max(u.get("credits") or 0, u.get("unigpt_reported_cost") or 0)
            if u.get("proxy_cost_unit") == "credits":
                spent["credits"] += u.get("proxy_cost") or 0
            spent["usd"] += pending.get("cost_usd") or 0
        for unit, cap in caps.items():
            if cap not in (None, "") and spent[unit] >= float(cap):
                raise AIBudgetExceeded(f"budget reached: {spent[unit]:.4f} of {float(cap):.4f} {unit} "
                                       f"(PDFA11Y_MAX_{'CREDITS' if unit == 'credits' else 'COST_USD'})")

    def call(self, role: str, req: AIRequest, model_cls: type[T], stage: str) -> tuple[T, AIResponse]:
        p = self.provider(role)
        self._check_budget()
        entry: dict[str, Any] = {"time": utcnow(), "role": role, "stage": stage, "purpose": req.purpose,
                                 "provider": p.name, "model": p.model, "prompt_version": req.prompt_version,
                                 "prompt_hash": req.prompt_hash(), "content_hash": req.content_hash(),
                                 "images": len(req.images), "status": "error"}
        attempt_req = req
        try:
            for attempt in range(2):
                if attempt:
                    # The current entry is appended only in finally; include its failed
                    # first response in the budget before sending a correction request.
                    self._check_budget(pending=entry)
                invalid = None
                schema_error = None
                resp = None
                try:
                    resp = p.generate_json(attempt_req)
                except AIOutputInvalid as exc:
                    invalid, resp = exc, exc.response
                if resp is not None:
                    if attempt:
                        resp.latency_s = round((entry.get("latency_s") or 0) + (resp.latency_s or 0), 3)
                        resp.usage = _add_usage(entry.get("usage") or {}, resp.usage or {})
                        if entry.get("cost_usd") is not None or resp.cost_usd is not None:
                            resp.cost_usd = (entry.get("cost_usd") or 0) + (resp.cost_usd or 0)
                    entry.update({"latency_s": resp.latency_s, "usage": resp.usage, "cost_usd": resp.cost_usd,
                                  "params": resp.params, "request_id": resp.request_id, "served_by": resp.served_by,
                                  "stop_reason": resp.stop_reason})
                entry["attempts"] = attempt + 1
                if invalid is None:
                    try:
                        parsed = model_cls.model_validate(resp.data)
                        entry["status"] = "ok"
                        return parsed, resp
                    except ValidationError as exc:
                        # Include field paths and error types, never document values.
                        detail = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['type']}"
                                           for e in exc.errors(include_input=False))[:500]
                        invalid = AIOutputInvalid("schema validation failed: " + detail)
                        schema_error = str(exc)[:500]
                entry["validation_error"] = str(invalid)[:300]
                if not invalid.retryable or resp is None or attempt == 1:
                    raise invalid
                correction = ("Your previous answer violated the schema: " + schema_error
                              + "\nReturn a corrected JSON object only." if schema_error is not None else
                              "Your previous answer was invalid: " + str(invalid)[:500]
                              + "\nReturn a complete corrected JSON object only.")
                attempt_req = AIRequest(purpose=req.purpose, system=req.system, schema=req.schema, images=req.images,
                                        max_tokens=req.max_tokens, prompt_version=req.prompt_version,
                                        user_text=req.user_text + "\n\n" + correction)
        except AIError as exc:
            from pdfa11y.infrastructure.secrets import redact
            msg = redact(str(exc))
            exc.args = (msg,)
            entry["status"] = type(exc).__name__
            entry["error"] = msg[:300]
            raise
        finally:
            with self._lock:
                self.ledger.append(entry)
            log.info("ai call role=%s purpose=%s model=%s status=%s", role, req.purpose, p.model, entry["status"])

    def totals(self) -> dict[str, Any]:
        tin = sum((e.get("usage") or {}).get("input_tokens", 0) for e in self.ledger)
        tout = sum((e.get("usage") or {}).get("output_tokens", 0) for e in self.ledger)
        cost = sum(e.get("cost_usd") or 0 for e in self.ledger)
        credits = sum((e.get("usage") or {}).get("credits") or 0 for e in self.ledger)
        reported = sum((e.get("usage") or {}).get("unigpt_reported_cost") or 0 for e in self.ledger)
        proxy: dict[str, float] = {}
        for e in self.ledger:
            u = e.get("usage") or {}
            if u.get("proxy_cost") is not None:
                proxy[u.get("proxy_cost_unit") or "usd"] = proxy.get(u.get("proxy_cost_unit") or "usd", 0) + u["proxy_cost"]
        return {"calls": len(self.ledger), "ok": sum(e["status"] == "ok" for e in self.ledger),
                "input_tokens": tin, "output_tokens": tout, "estimated_cost_usd": round(cost, 6),
                "unigpt_credits": round(credits, 8), "unigpt_reported_cost": round(reported, 8),
                "proxy_cost_by_unit": {k: round(v, 8) for k, v in proxy.items()},
                "latency_s": round(sum(e.get("latency_s") or 0 for e in self.ledger), 3)}
