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


class FakeTableGateway(FakeGateway):
    """Scripted table answers built from the segment ids of the request; page answers come back out of order."""

    def call(self, role, req, model_cls, stage):
        with self.lock:
            if self.budget_after is not None and self.sent >= self.budget_after:
                raise AIBudgetExceeded("budget reached")
            self.sent += 1
            self.ledger.append({"status": "ok", "provider": "fake", "model": "fake"})
        segs = []  # "s3 | [x0, top, x1, bottom] | text" -> rows of segments at the same height
        for ln in req.user_text.splitlines():
            parts = ln.split(" | ")
            if len(parts) >= 2 and parts[1].startswith("["):
                x0, top, _, _ = (int(v) for v in parts[1].strip("[]").split(","))
                segs.append((round(top / 4), x0, parts[0].strip()))
        by_row: dict = {}
        for top, x0, sid in sorted(segs):
            by_row.setdefault(top, []).append(sid)
        rows = [ids for ids in by_row.values() if len(ids) >= 2]
        h = int(hashlib.sha256(req.user_text.encode()).hexdigest(), 16)
        time.sleep((h % 5) * 0.02)
        if req.user_text.startswith("Page 2."):
            raise AIError("scripted failure")
        data = {"tables": [{"rows": [{"cells": [{"ids": [i], "header": r == 0 or c == 0} for c, i in enumerate(ids)]}
                                     for r, ids in enumerate(rows)], "confidence": 0.9}]}
        return model_cls.model_validate(data), SimpleNamespace(provider="fake", model="fake")


def _run_tables(svc, pdf, gw, monkeypatch, workers):
    from pdfa11y.adapters.ai.tables import GenAITables, GenAITablesParams
    from pdfa11y.ir.models import DocumentIR
    monkeypatch.setenv("PDFA11Y_AI_CONCURRENCY", str(workers))
    rs = svc.process_file(pdf, "baseline", {"no_cache": True, "pdfeval": False})
    ir = DocumentIR.model_validate_json((rs.run_dir / "ir.json").read_text())
    ctx = SimpleNamespace(ai=gw, settings=svc.settings, working_pdf=pdf)
    res = GenAITables().run(ir, ctx, GenAITablesParams(cue_first=False, use_image=False))
    tree = sorted((e.role.value, e.parent_id, tuple(e.children)) for e in res.ir.elements.values())
    issues = sorted((i.code, i.page) for i in res.ir.issues)
    return tree, issues, dict(res.counts)


def _three_table_pages(fixtures_dir, tmp_path):
    import pikepdf
    src = pikepdf.open(fixtures_dir / "pilot" / "table.pdf")
    out = pikepdf.new()
    for _ in range(3):
        out.pages.extend(src.pages)
    path = tmp_path / "three_tables.pdf"
    out.save(path)
    return path


def test_tables_parallel_equals_sequential(svc, fixtures_dir, monkeypatch, tmp_path):
    pdfs = [fixtures_dir / "pilot" / "tagged_broken.pdf", fixtures_dir / "pilot" / "two_column.pdf",
            _three_table_pages(fixtures_dir, tmp_path)]
    applied = 0
    for pdf in pdfs:
        seq = _run_tables(svc, pdf, FakeTableGateway(), monkeypatch, 1)
        par = _run_tables(svc, pdf, FakeTableGateway(), monkeypatch, 4)
        assert seq == par, pdf.name
        c = seq[2]
        assert c.get("pages_sent", 0) + c.get("page_errors", 0) == c["candidate_pages"] >= 2
        applied += c.get("accepted", 0) + c.get("replaced", 0) + c.get("revised", 0)
    assert applied >= 2  # the comparison covers tables that were actually written into the IR


def test_tables_budget_stop_and_unavailable_in_parallel(svc, fixtures_dir, monkeypatch):
    pdf = fixtures_dir / "pilot" / "two_column.pdf"
    gw = FakeTableGateway(budget_after=1)
    _, issues, counts = _run_tables(svc, pdf, gw, monkeypatch, 4)
    assert gw.sent == 1 and any(code == "structure.genai_budget_reached" for code, _ in issues)

    class Down(FakeTableGateway):
        def call(self, *a, **k):
            raise AIUnavailable("down")
    with pytest.raises(AIUnavailable):
        _run_tables(svc, pdf, Down(), monkeypatch, 4)


class FakeRefineGateway(FakeGateway):
    """Scripted refine answers: roles and page orders derived from the request; answers come back out of order."""

    def call(self, role, req, model_cls, stage):
        with self.lock:
            self.sent += 1
            self.ledger.append({"status": "ok", "provider": "fake", "model": "fake"})
        h = int(hashlib.sha256(req.user_text.encode()).hexdigest(), 16)
        time.sleep((h % 5) * 0.02)
        if h % 5 == 0:
            raise AIError("scripted failure")
        blocks, orders = [], []
        for ln in req.user_text.splitlines():
            parts = ln.split(" | ")
            if len(parts) >= 6 and parts[1].startswith("page "):
                k = int(hashlib.sha256(parts[0].encode()).hexdigest(), 16)
                blocks.append({"id": parts[0], "role": ["P", "H2", "H3", "Caption"][k % 4], "confidence": 0.9})
            elif ln.startswith("page ") and ": " in ln:
                page, ids = ln.split(": ", 1)
                ids = ids.split()
                r = h % max(len(ids), 1)  # differs per chunk, so chunks sharing a page propose different orders
                orders.append({"page": int(page.split()[1]), "order": ids[r:] + ids[:r], "confidence": 0.9})
        return model_cls.model_validate({"blocks": blocks, "page_orders": orders}), \
            SimpleNamespace(provider="fake", model="fake", prompt_version="x", request_id=None, served_by=None)


def _run_refine(svc, pdf, gw, monkeypatch, workers):
    from pdfa11y.adapters.ai.stage_adapters import LLMStructureRefiner, RefineParams
    from pdfa11y.ir.models import DocumentIR
    monkeypatch.setenv("PDFA11Y_AI_CONCURRENCY", str(workers))
    rs = svc.process_file(pdf, "baseline", {"no_cache": True, "pdfeval": False})
    ir = DocumentIR.model_validate_json((rs.run_dir / "snapshots" / "02_layout_pdfminer_grounded.json").read_text())
    ctx = SimpleNamespace(ai=gw, settings=svc.settings, working_pdf=pdf)
    res = LLMStructureRefiner().run(ir, ctx, RefineParams(max_blocks_per_call=4))
    out = res.ir

    def walk(eid, d=0, acc=None):
        acc = [] if acc is None else acc
        e = out.elements[eid]
        acc.append((d, e.role.value, e.text[:30]))
        for c in e.children:
            walk(c, d + 1, acc)
        return acc
    return walk(out.root_id), sorted((i.code, i.message) for i in out.issues), dict(res.counts)


@pytest.mark.parametrize("name", ["two_column.pdf", "tagged_broken.pdf"])
def test_refine_chunks_parallel_equal_sequential(svc, fixtures_dir, monkeypatch, name):
    pdf = fixtures_dir / "pilot" / name
    seq = _run_refine(svc, pdf, FakeRefineGateway(), monkeypatch, 1)
    par = _run_refine(svc, pdf, FakeRefineGateway(), monkeypatch, 4)
    assert seq == par
    c = seq[2]
    assert c["blocks_sent"] >= 8 and c["role_changes"] >= 1  # several chunks, answers actually applied


def test_refine_unavailable_is_raised(svc, fixtures_dir, monkeypatch):
    class Down(FakeRefineGateway):
        def call(self, *a, **k):
            raise AIUnavailable("down")
    with pytest.raises(AIUnavailable):
        _run_refine(svc, fixtures_dir / "pilot" / "two_column.pdf", Down(), monkeypatch, 4)


def test_gateway_counts_both_attempts():
    from pdfa11y.adapters.ai.base import AIRequest, AIResponse
    from pdfa11y.adapters.ai.gateway import AIGateway
    from pydantic import BaseModel

    class Out(BaseModel):
        items: list[str]

    answers = [{"items": {"a": 1}}, {"items": ["a"]}]

    class Prov:
        name, model, local = "fake", "fake", True

        def generate_json(self, req):
            d = answers.pop(0)
            return AIResponse(data=d, raw_text="", provider="fake", model="fake", latency_s=2.0,
                              usage={"input_tokens": 100, "output_tokens": 10, "proxy_cost": 0.01,
                                     "proxy_cost_unit": "credits"}, cost_usd=None)
    gw = AIGateway(allow_external=True)
    gw._providers["llm"] = Prov()
    out, resp = gw.call("llm", AIRequest(purpose="t", system="s", user_text="u", schema={}), Out, stage="x")
    e = gw.ledger[-1]
    assert out.items == ["a"] and e["attempts"] == 2 and e["latency_s"] == 4.0
    assert e["usage"]["input_tokens"] == 200 and e["usage"]["output_tokens"] == 20
    assert abs(e["usage"]["proxy_cost"] - 0.02) < 1e-9 and e["usage"]["proxy_cost_unit"] == "credits"
    assert abs(gw.spent()["credits"] - 0.02) < 1e-9 and e["cost_usd"] is None
