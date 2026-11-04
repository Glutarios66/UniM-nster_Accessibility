"""GenAI adapters against a scripted test server (real SDK, real gateway, real grounding)."""

from __future__ import annotations

import json
import os

import pytest

from fake_anthropic import FakeAnthropic


def _system_text(body) -> str:
    s = body.get("system")
    return s if isinstance(s, str) else " ".join(b.get("text", "") for b in (s or []))


@pytest.fixture()
def genai_env(monkeypatch):
    from pdfa11y.infrastructure.settings import reset_settings_cache
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setenv("PDFA11Y_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("PDFA11Y_VLM_PROVIDER", "anthropic")
    monkeypatch.setenv("PDFA11Y_EVAL_VLM_PROVIDER", "anthropic")
    monkeypatch.setenv("PDFA11Y_EVAL_VLM_MODEL", "claude-sonnet-5-5")
    monkeypatch.setenv("PDFA11Y_ALLOW_EXTERNAL_AI", "true")
    monkeypatch.setenv("PDFA11Y_AI_MAX_RETRIES", "0")
    reset_settings_cache()
    yield
    reset_settings_cache()


def responder_factory(state):
    def respond(body):
        sysmsg = _system_text(body)
        user = body["messages"][0]["content"][-1]["text"]
        if "alternative text for figures" in sysmsg:
            return {"decorative": False, "alt_text": "Bar chart of documents per quarter; values rise, then fall.",
                    "figure_type": "chart", "confidence": 0.9, "rationale": "five bars"}
        if "rule-based analyser" in sysmsg:
            ids = [ln.split(" | ")[0] for ln in user.split("\n") if " | page " in ln]
            target = next(ln.split(" | ")[0] for ln in user.split("\n") if "The main contributions" in ln)
            state["target"] = target
            blocks = [{"id": target, "role": "H4", "confidence": 0.95},
                      {"id": "e99999", "role": "H1", "confidence": 0.99}]  # hallucinated ID -> must be ignored
            return {"blocks": blocks, "page_orders": [{"page": 0, "order": ids[:2], "confidence": 0.9}],  # not a permutation
                    "notes": "test"}
        if "layout of one rendered PDF page" in sysmsg:
            return {"regions": state["regions"].pop(0) if state["regions"] else []}
        if "independent accessibility evaluator" in sysmsg:
            return {"criteria": [
                {"criterion": "alt_text", "applicable": True, "score": 2, "confidence": 0.7, "rationale": "ok"},
                {"criterion": "reading_order", "applicable": True, "score": 3, "confidence": 0.8, "rationale": "ok"},
                {"criterion": "headings", "applicable": True, "score": 3, "confidence": 0.8, "rationale": "ok"},
                {"criterion": "figure_captions", "applicable": True, "score": 2, "confidence": 0.6, "rationale": "ok"},
                {"criterion": "tables", "applicable": False, "score": 0, "confidence": 0.9, "rationale": "none"},
                {"criterion": "lists", "applicable": True, "score": 3, "confidence": 0.8, "rationale": "ok"}]}
        raise AssertionError("unexpected prompt")
    return respond


def test_external_ai_requires_consent(fixtures_dir, monkeypatch, genai_env):
    from pdfa11y.adapters.ai.gateway import provider_status
    from pdfa11y.infrastructure.settings import reset_settings_cache
    monkeypatch.setenv("PDFA11Y_ALLOW_EXTERNAL_AI", "false")
    reset_settings_cache()
    st = provider_status("llm")
    assert st["configured"] and not st["available"] and "external transmission disabled" in st["detail"]


def test_hybrid_pipeline_grounded_refinement_and_alt(fixtures_dir, monkeypatch, genai_env, svc):
    state: dict = {"regions": []}
    with FakeAnthropic(responder_factory(state)) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(fixtures_dir / "pilot" / "report_figure.pdf", "hybrid", {"no_cache": True, "semantic_eval": True})
    assert rs.status in ("succeeded", "partial"), rs.error
    run = svc.get_run(rs.run_id)
    st = {s["adapter"]: s for s in run["stages"]}
    assert st["llm_refine"]["status"] == "ok"
    assert "unknown_ids=1" in st["llm_refine"]["summary"] and "orders_rejected=1" in st["llm_refine"]["summary"]
    assert st["genai_alt_text"]["status"] == "ok" and "alt_set=1" in st["genai_alt_text"]["summary"]
    from pdfa11y.devtools.inspect import structure_tree
    tree = json.dumps(structure_tree(rs.output_pdf))
    assert "Bar chart of documents per quarter" in tree
    assert '"H4"' in tree  # LLM-proposed role (grounded to an existing block) written to the PDF
    calls = json.loads((rs.run_dir / "ai_calls.json").read_text())
    assert {c["purpose"] for c in calls} == {"structure_refine", "alt_text", "semantic_eval"}
    assert all(c["status"] == "ok" and c["prompt_hash"] and "usage" in c for c in calls)
    assert all("Accessible documents" not in json.dumps(c) for c in calls)  # no document text in the ledger
    assert rs.metrics["ai"]["estimated_cost_usd"] > 0
    rep = json.loads((rs.run_dir / "evaluation_report.json").read_text())
    g = [c for c in rep["checks"] if c["method"].startswith("genai:")]
    assert g and all(c["method"] == "genai:anthropic/claude-sonnet-5-5" for c in g)
    assert rep["metrics"]["semantic_mean_score_0_3"] is not None
    # requests used structured output and the refusal fallback
    req = fake.requests[0]["body"]
    assert req["output_config"]["format"]["type"] == "json_schema" and req.get("fallbacks") == "default"
    assert "temperature" not in req


def test_image_first_rejects_ungrounded_regions(fixtures_dir, monkeypatch, genai_env, svc):
    pdf = fixtures_dir / "pilot" / "german.pdf"
    page0 = [
        {"role": "title", "level": 1, "bbox": [50, 40, 900, 110], "text_start": "Leitfaden für barrierefreie", "alt_text": "",
         "confidence": 0.9},
        {"role": "paragraph", "level": 0, "bbox": [50, 120, 950, 950], "text_start": "Einleitung", "alt_text": "",
         "confidence": 0.5},
        {"role": "heading", "level": 2, "bbox": [50, 500, 900, 560], "text_start": "Completely invented heading text",
         "alt_text": "", "confidence": 0.9},
    ]
    state = {"regions": [page0]}
    with FakeAnthropic(responder_factory(state)) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(pdf, "image_first", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    run = svc.get_run(rs.run_id)
    s = next(x for x in run["stages"] if x["adapter"] == "vlm_page_structure")
    assert "rejected_unaligned=1" in s["summary"]
    decisions = run["decisions"]
    assert any(d["rule"] == "vlm.align.reject" for d in decisions)
    from pdfa11y.devtools.inspect import structure_tree
    tree = json.dumps(structure_tree(rs.output_pdf))
    assert "Completely invented" not in tree and "Leitfaden" in tree


def test_refusal_is_reported(fixtures_dir, monkeypatch, genai_env):
    from pdfa11y.adapters.ai.base import AIRefusal, AIRequest
    from pdfa11y.adapters.ai.gateway import AIGateway
    from pdfa11y.adapters.ai.stage_adapters import AltTextOut
    with FakeAnthropic(lambda body: {"_refusal": True}) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        gw = AIGateway(allow_external=True)
        with pytest.raises(AIRefusal):
            gw.call("vlm", AIRequest(purpose="alt_text", system="s", user_text="u", schema={"type": "object"}),
                    AltTextOut, stage="enrich")
    assert gw.ledger[-1]["status"] == "AIRefusal"
    assert os.environ["ANTHROPIC_API_KEY"] == "test-key-not-real"
