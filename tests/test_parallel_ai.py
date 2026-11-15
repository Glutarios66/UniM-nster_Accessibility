"""E2: bounded parallel GenAI calls give the same results as the sequential loop."""

from __future__ import annotations

import hashlib
import threading
import time
from types import SimpleNamespace

import pytest

from pdfa11y.adapters.ai.base import AIBudgetExceeded, AIError, AIUnavailable
from pdfa11y.adapters.ai.parallel import NotSent, ai_concurrency, call_all


def test_call_all_keeps_order_and_returns_exceptions():
    def fn(i):
        time.sleep(0.02 * (5 - i))  # later items finish first
        if i == 2:
            raise AIError("boom")
        return i * 10
    for workers in (1, 4):
        res = call_all(fn, list(range(5)), workers=workers)
        assert [r if not isinstance(r, Exception) else "err" for r in res] == [0, 10, "err", 30, 40]


def test_call_all_stops_like_the_sequential_loop():
    started = []
    lock = threading.Lock()

    def fn(i):
        with lock:
            started.append(i)
        time.sleep(0.01)
        if i == 3:
            raise AIBudgetExceeded("cap")
        return i
    res = call_all(fn, list(range(20)), stop_on=(AIBudgetExceeded,), workers=1)
    assert started == [0, 1, 2, 3] and isinstance(res[3], AIBudgetExceeded) and isinstance(res[4], NotSent)
    started.clear()
    res = call_all(fn, list(range(20)), stop_on=(AIBudgetExceeded,), workers=4)
    assert isinstance(res[3], AIBudgetExceeded)
    # a worker may pick up one more item before the stop is seen; the real gateway re-checks the budget in each call
    assert len(started) <= 3 + 1 + 4
    assert all(isinstance(r, NotSent) for i, r in enumerate(res) if i not in started)


def test_concurrency_setting(monkeypatch):
    monkeypatch.delenv("PDFA11Y_AI_CONCURRENCY", raising=False)
    assert ai_concurrency() == 2
    for raw, want in (("1", 1), ("4", 4), ("99", 8), ("0", 1), ("x", 2)):
        monkeypatch.setenv("PDFA11Y_AI_CONCURRENCY", raw)
        assert ai_concurrency() == want


class FakeGateway:
    """Scripted gateway: the answer depends only on the request content; answers come back out of order."""

    def __init__(self, budget_after=None):
        self.ledger = []
        self.lock = threading.Lock()
        self.budget_after = budget_after
        self.sent = 0

    def provider(self, role):
        return SimpleNamespace(name="fake", model="fake")

    def call(self, role, req, model_cls, stage):
        with self.lock:
            if self.budget_after is not None and self.sent >= self.budget_after:
                raise AIBudgetExceeded("budget reached")
            self.sent += 1
        h = int(hashlib.sha256(req.images[0].data + req.user_text.encode()).hexdigest(), 16)
        time.sleep((h % 7) * 0.01)
        kind = h % 5
        with self.lock:
            self.ledger.append({"status": "ok", "provider": "fake", "model": "fake"})
        if kind == 4:
            raise AIError("scripted failure")
        data = {"decorative": kind == 3, "alt_text": f"Figure {h % 1000}", "figure_type": "photo",
                "confidence": 0.3 if kind == 2 else 0.95, "rationale": "scripted"}
        resp = SimpleNamespace(provider="fake", model="fake")
        return model_cls.model_validate(data), resp


def _ir_with_figures(svc, fixtures_dir, n=12):
    from pdfa11y.ir.models import DocumentIR, Role
    rs = svc.process_file(fixtures_dir / "pilot" / "report_figure.pdf", "baseline", {"no_cache": True})
    ir = DocumentIR.model_validate_json((rs.run_dir / "ir.json").read_text())
    fig = next(e for e in ir.elements.values() if e.role == Role.FIGURE and e.bbox is not None)
    root = ir.elements[ir.root_id]
    for k in range(n):  # shifted copies: different crops, therefore different scripted answers
        d = 3.0 * (k + 1)
        b = fig.bbox.model_copy(update={"x0": fig.bbox.x0 + d, "x1": fig.bbox.x1 + d})
        c = fig.model_copy(deep=True, update={"id": f"{fig.id}_c{k}", "bbox": b, "alt": None, "caption_id": None,
                                              "parent_id": ir.root_id})
        c.attributes.pop("alt_source", None)
        ir.elements[c.id] = c
        root.children.append(c.id)
    return ir, fixtures_dir / "pilot" / "report_figure.pdf"


def _run_alt(ir, pdf, svc, gw, monkeypatch, workers):
    from pdfa11y.adapters.ai.stage_adapters import AltTextParams, GenAIAltText
    monkeypatch.setenv("PDFA11Y_AI_CONCURRENCY", str(workers))
    ctx = SimpleNamespace(ai=gw, settings=svc.settings, working_pdf=pdf)
    res = GenAIAltText().run(ir.model_copy(deep=True), ctx, AltTextParams(check_language=False))
    figs = {e.id: (e.role.value, e.alt, e.decorative, e.parent_id) for e in res.ir.elements.values()}
    issues = sorted((i.code, i.element_id) for i in res.ir.issues)
    return figs, issues, {k: v for k, v in res.counts.items()}, res.ir.elements[res.ir.root_id].children


def test_alt_text_parallel_equals_sequential(svc, fixtures_dir, monkeypatch):
    ir, pdf = _ir_with_figures(svc, fixtures_dir)
    seq = _run_alt(ir, pdf, svc, FakeGateway(), monkeypatch, 1)
    par = _run_alt(ir, pdf, svc, FakeGateway(), monkeypatch, 4)
    assert seq == par
    counts = seq[2]
    assert counts["requested"] >= 12 and counts["errors"] > 0 and counts["decorative"] > 0 and counts["rejected"] > 0


def test_alt_text_budget_stop_in_parallel(svc, fixtures_dir, monkeypatch):
    ir, pdf = _ir_with_figures(svc, fixtures_dir)
    gw = FakeGateway(budget_after=5)
    figs, issues, counts, _ = _run_alt(ir, pdf, svc, gw, monkeypatch, 4)
    assert gw.sent == 5 and counts["budget_stop"] >= 1
    assert ("enrich.genai_budget_reached", None) in issues
    gw1 = FakeGateway(budget_after=5)
    _, _, counts1, _ = _run_alt(ir, pdf, svc, gw1, monkeypatch, 1)
    assert gw1.sent == 5 and counts1["budget_stop"] == counts1["requested"] - 5


def test_alt_text_unavailable_is_raised(svc, fixtures_dir, monkeypatch):
    ir, pdf = _ir_with_figures(svc, fixtures_dir, n=3)

    class Down(FakeGateway):
        def call(self, *a, **k):
            raise AIUnavailable("down")
    with pytest.raises(AIUnavailable):
        _run_alt(ir, pdf, svc, Down(), monkeypatch, 4)
