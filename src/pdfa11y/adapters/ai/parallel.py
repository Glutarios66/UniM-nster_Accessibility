"""Bounded parallel GenAI requests for one stage (E2).

Only the network calls run in threads. Adapters prepare all requests in the main thread in document order and apply
the results in the same order, so the IR is never touched concurrently. ``PDFA11Y_AI_CONCURRENCY`` (default 2, 1 =
strictly sequential as before): uniGPT allows 4 parallel requests per key and the API runs 2 workers by default.
Once a call raises one of ``stop_on`` (budget reached, provider unavailable), requests not started yet are cancelled,
as the sequential loop would not have sent them. Requests already in flight finish, so the budget cap can be
overshot by at most ``concurrency - 1`` calls; a request a worker picks up before the cancellation runs through
``AIGateway.call``, which checks the budget again and raises without sending.
"""

from __future__ import annotations

import os
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from typing import Any, Callable, Sequence


class NotSent(Exception):
    """The request was not sent because an earlier one stopped the stage."""


def ai_concurrency() -> int:
    try:
        n = int(os.environ.get("PDFA11Y_AI_CONCURRENCY", "2"))
    except ValueError:
        n = 2
    return max(1, min(n, 8))


def call_all(fn: Callable[[Any], Any], items: Sequence[Any], stop_on: tuple[type[BaseException], ...] = (),
             workers: int | None = None) -> list[Any]:
    """``fn(item)`` for every item; returns results or the raised exceptions, in the order of ``items``."""
    workers = ai_concurrency() if workers is None else max(1, workers)
    out: list[Any] = [NotSent()] * len(items)
    if workers == 1 or len(items) <= 1:
        for i, it in enumerate(items):
            try:
                out[i] = fn(it)
            except Exception as exc:  # noqa: BLE001 - handed back to the caller in order
                out[i] = exc
                if isinstance(exc, stop_on):
                    break
        return out
    with ThreadPoolExecutor(max_workers=min(workers, len(items)), thread_name_prefix="ai") as pool:
        futures = [pool.submit(fn, it) for it in items]
        pending = set(futures)
        while pending:
            done, pending = wait(pending, return_when=FIRST_EXCEPTION)
            if stop_on and any(f.exception() is not None and isinstance(f.exception(), stop_on) for f in done):
                for f in pending:
                    f.cancel()
                pending = {f for f in pending if not f.cancelled()}
        for i, f in enumerate(futures):
            if f.cancelled():
                continue
            exc = f.exception()
            out[i] = exc if exc is not None else f.result()
    return out
