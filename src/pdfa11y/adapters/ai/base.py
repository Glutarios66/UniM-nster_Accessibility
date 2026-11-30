from __future__ import annotations

import abc
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Optional


class AIError(RuntimeError):
    pass


class AIUnavailable(AIError):
    """Provider not configured, not reachable, or transmission not permitted."""


class AIBudgetExceeded(AIError):
    """The credit/cost cap (PDFA11Y_MAX_CREDITS / PDFA11Y_MAX_COST_USD) is reached; nothing was sent."""


class AIRefusal(AIError):
    pass


class AIOutputInvalid(AIError):
    """Model output did not satisfy the JSON schema / grounding constraints.

    A received but invalid response still consumes tokens and money. Keep its
    metadata for the gateway; raw content is never copied into the call ledger.
    """

    def __init__(self, message: str, *, response: Optional[AIResponse] = None, retryable: bool = True):
        super().__init__(message)
        self.response = response
        self.retryable = retryable


@dataclass
class AIImage:
    data: bytes
    media_type: str = "image/png"
    label: str = ""


@dataclass
class AIRequest:
    purpose: str
    system: str
    user_text: str
    schema: dict[str, Any]
    images: list[AIImage] = field(default_factory=list)
    max_tokens: int = 4000
    prompt_version: str = "1"

    def prompt_hash(self) -> str:
        """Hash of the prompt *template* inputs (system + schema + version), not the document content."""
        return hashlib.sha256(json.dumps([self.purpose, self.prompt_version, self.system, self.schema],
                                         sort_keys=True).encode()).hexdigest()[:16]

    def content_hash(self) -> str:
        h = hashlib.sha256(self.user_text.encode())
        for im in self.images:
            h.update(hashlib.sha256(im.data).digest())
        return h.hexdigest()[:16]


@dataclass
class AIResponse:
    data: dict[str, Any]
    raw_text: str
    provider: str
    model: str
    latency_s: float
    usage: dict[str, Any] = field(default_factory=dict)
    cost_usd: Optional[float] = None
    request_id: Optional[str] = None
    stop_reason: Optional[str] = None
    params: dict[str, Any] = field(default_factory=dict)
    served_by: Optional[str] = None


class AIProvider(abc.ABC):
    name: str = "abstract"
    local: bool = False
    # coordinate convention the model follows for image boxes: "norm1000" (0-1000, origin top-left) or "pixels"
    # (Claude answers in pixels even when asked for 0-1000)
    bbox_units: str = "norm1000"

    def __init__(self, model: str, timeout_s: float = 120.0, max_retries: int = 3, **opts: Any):
        self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.opts = opts

    @abc.abstractmethod
    def configured(self) -> tuple[bool, str]:
        ...

    @abc.abstractmethod
    def generate_json(self, req: AIRequest) -> AIResponse:
        ...

    @property
    def supports_vision(self) -> bool:
        return True
