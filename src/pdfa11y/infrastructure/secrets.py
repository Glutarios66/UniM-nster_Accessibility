"""User-supplied AI keys ("bring your own key") for single runs: memory only.

The REST API accepts a user's own provider key (``X-AI-Key``) for OpenAI, Anthropic or Gemini. Such a key is

* never written to the database, the run directory, the ledger or a log: the run options only carry a random
  reference (``byok.ref``) plus provider and model;
* held in the :data:`VAULT` of the API process until the embedded worker claims the run, then handed to the run's
  child process through the process start arguments (``workers/worker.py``) and set there as the provider's
  environment variable. Other runs and other processes never see it;
* lost when the API process restarts or when it is not claimed within ``PDFA11Y_BYOK_TTL_S`` (default 6 h); the run
  then fails with a message asking to resubmit. Separate ``pdfa11y worker`` processes cannot run such jobs.

:func:`redact` removes registered keys and common key shapes from error texts before they reach the ledger or the
IR issues (providers sometimes echo a masked key in a 401 message).
"""

from __future__ import annotations

import os
import re
import secrets as _secrets
import threading
import time
from typing import Optional

_PATTERNS = [re.compile(p) for p in (r"sk-[A-Za-z0-9_\-]{8,}", r"AIza[0-9A-Za-z_\-]{20,}", r"pa11y_[A-Za-z0-9_\-]{20,}")]
_registered: set[str] = set()
_lock = threading.Lock()


def register(value: Optional[str]) -> None:
    """Mark a secret value so that :func:`redact` removes it (ignored when shorter than 8 characters)."""
    if value and len(value) >= 8:
        with _lock:
            _registered.add(value)


def redact(text: str) -> str:
    with _lock:
        values = sorted(_registered, key=len, reverse=True)
    for v in values:
        text = text.replace(v, "[redacted]")
    for p in _PATTERNS:
        text = p.sub("[redacted]", text)
    return text


class SecretVault:
    """In-process store: reference -> environment overrides for a run, usable ``uses`` times, with expiry."""

    def __init__(self, ttl_s: Optional[float] = None):
        self.ttl_s = float(ttl_s if ttl_s is not None else os.environ.get("PDFA11Y_BYOK_TTL_S", 6 * 3600))
        self._items: dict[str, tuple[dict[str, str], int, float]] = {}
        self._lock = threading.Lock()

    def _expire(self) -> None:
        t = time.monotonic()
        for ref in [r for r, (_, _, exp) in self._items.items() if exp < t]:
            del self._items[ref]

    def put(self, env: dict[str, str], uses: int) -> str:
        ref = "byok-" + _secrets.token_hex(16)
        with self._lock:
            self._expire()
            self._items[ref] = (dict(env), max(1, uses), time.monotonic() + self.ttl_s)
        return ref

    def take(self, ref: str) -> Optional[dict[str, str]]:
        with self._lock:
            self._expire()
            item = self._items.get(ref)
            if item is None:
                return None
            env, uses, exp = item
            if uses <= 1:
                del self._items[ref]
            else:
                self._items[ref] = (env, uses - 1, exp)
            return dict(env)

    def discard(self, ref: str) -> None:
        with self._lock:
            self._items.pop(ref, None)

    def __len__(self) -> int:
        with self._lock:
            self._expire()
            return len(self._items)


VAULT = SecretVault()
