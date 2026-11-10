"""GenAI adapters against a scripted test server (real SDK, real gateway, real grounding)."""

from __future__ import annotations

import json
import os
import re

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
            regs = state["regions"].pop(0) if state["regions"] else []
            m = re.search(r"in pixels of the page image \((\d+) x (\d+) px\)", sysmsg)
            state.setdefault("page_prompts", []).append("pixels" if m else "norm1000")
            if m and not state.get("raw_boxes"):  # the scripted boxes are 0-1000; answer like Claude, in pixels
                w, h = int(m.group(1)), int(m.group(2))
                regs = [dict(r, bbox=[r["bbox"][0] * w / 1000, r["bbox"][1] * h / 1000,
                                      r["bbox"][2] * w / 1000, r["bbox"][3] * h / 1000]) for r in regs]
            return {"regions": regs}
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
    assert state["page_prompts"] == ["pixels"]  # Claude is asked for pixel coordinates of the image
    assert "bbox_units=pixels" in s["summary"]


def test_image_first_reads_unexpected_pixel_boxes(fixtures_dir, monkeypatch, genai_env, svc):
    """A provider asked for 0-1000 that answers in image pixels (values > 1000) is detected and converted."""
    from pdfa11y.adapters.ai.anthropic_provider import AnthropicProvider
    monkeypatch.setattr(AnthropicProvider, "bbox_units", "norm1000")
    # german.pdf page 1 rendered at render_px=1400 (A4 portrait): about 990 x 1400 px
    title = {"role": "title", "level": 1, "bbox": [50 * 0.99, 40 * 1.4, 900 * 0.99, 110 * 1.4],
             "text_start": "Leitfaden für barrierefreie", "alt_text": "", "confidence": 0.9}
    para = {"role": "paragraph", "level": 0, "bbox": [50 * 0.99, 120 * 1.4, 950 * 0.99, 950 * 1.4],
            "text_start": "Einleitung", "alt_text": "", "confidence": 0.5}
    state = {"regions": [[title, para]], "raw_boxes": True}
    with FakeAnthropic(responder_factory(state)) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(fixtures_dir / "pilot" / "german.pdf", "image_first", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    run = svc.get_run(rs.run_id)
    s = next(x for x in run["stages"] if x["adapter"] == "vlm_page_structure")
    assert state["page_prompts"] == ["norm1000"]
    assert "pages_pixel_boxes_detected=1" in s["summary"] and "aligned=2" in s["summary"]
    assert any(d["rule"] == "vlm.bbox.pixels_detected" for d in run["decisions"])


def test_image_first_table_region_gets_rule_cells(fixtures_dir, monkeypatch, genai_env, svc):
    """Regression (2026-11-08): the rule-based Table element has no pages of its own, so table regions of a
    detector were never matched and the table was written as a P (table_without_cells)."""
    table = {"role": "table", "level": 0, "bbox": [130, 275, 870, 420], "text_start": "Document type Checked Passed Failed",
             "alt_text": "", "confidence": 0.9}
    state = {"regions": [[table]]}
    with FakeAnthropic(responder_factory(state)) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(fixtures_dir / "pilot" / "table.pdf", "image_first", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    run = svc.get_run(rs.run_id)
    s = next(x for x in run["stages"] if x["adapter"] == "vlm_page_structure")
    assert "tables_from_rules=1" in s["summary"]
    from pdfa11y.devtools.inspect import structure_tree
    tree = json.dumps(structure_tree(rs.output_pdf))
    assert '"Table"' in tree and '"TH"' in tree and '"TD"' in tree


def _pdf_with_form_artifact(path):
    """One page: body text in the page stream and author-marked /Artifact text inside a form XObject."""
    import pikepdf
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    res = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    form = pikepdf.Stream(pdf, b"/Artifact BMC BT /F1 10 Tf 72 430 Td (Running brochure banner text) Tj ET EMC")
    form.Type, form.Subtype = pikepdf.Name.XObject, pikepdf.Name.Form
    form.BBox, form.Resources = pikepdf.Array([0, 0, 595, 842]), res
    body = (b"BT /F1 12 Tf 72 700 Td (Accessible documents need a structure tree.) Tj ET "
            b"BT /F1 12 Tf 72 680 Td (Every paragraph must be tagged as such.) Tj ET q /Fx0 Do Q")
    page = pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=pikepdf.Array([0, 0, 595, 842]),
                                           Resources=pikepdf.Dictionary(Font=res.Font, XObject=pikepdf.Dictionary(Fx0=form)),
                                           Contents=pikepdf.Stream(pdf, body)))
    pdf.pages.append(page)
    pdf.Root.Lang = pikepdf.String("en")
    pdf.save(path)
    return path


def test_image_first_keeps_author_artifacts_in_form_xobjects(tmp_path, monkeypatch, genai_env, svc):
    """Regression (2026-11-08, Erstsemester): a VLM region covering author-marked /Artifact text inside a form
    XObject must not tag it; the region path takes the rule pass's artifact (PDF/UA-1 7.1-1/-2)."""
    pdf = _pdf_with_form_artifact(tmp_path / "form_artifact.pdf")
    para = {"role": "paragraph", "level": 0, "bbox": [50, 100, 950, 600], "text_start": "Accessible documents need",
            "alt_text": "", "confidence": 0.8}
    state = {"regions": [[para]]}
    with FakeAnthropic(responder_factory(state)) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(pdf, "image_first", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    run = svc.get_run(rs.run_id)
    s = next(x for x in run["stages"] if x["adapter"] == "vlm_page_structure")
    assert "form_artifacts_from_rules=1" in s["summary"]
    ir = json.loads((rs.run_dir / "ir.json").read_text())
    sp = {x["id"]: x for p in ir["pages"] for x in p["spans"]}
    owners = {c["ref_id"]: e["role"] for e in ir["elements"].values() for c in e["content"] if c["kind"] == "span"}
    form = [i for i, x in sp.items() if x["in_form_xobject"]]
    assert form and all(sp[i]["source_artifact"] for i in form)
    assert {owners[i] for i in form} == {"Artifact"}
    assert any(owners.get(i) == "P" for i, x in sp.items() if not x["in_form_xobject"])
    from pdfa11y.devtools.inspect import structure_tree
    assert "Running brochure banner" not in json.dumps(structure_tree(rs.output_pdf))


def test_openai_and_gemini_request_parameters(monkeypatch):
    from pdfa11y.adapters.ai.openai_compat import OpenAICompatibleProvider
    from pdfa11y.adapters.ai.openai_provider import GeminiProvider, OpenAIProvider
    # OpenAI reasoning models: max_completion_tokens, no temperature, larger output budget
    p = OpenAIProvider("gpt-5.5")
    assert p.sampling_params(2000) == {"max_completion_tokens": 2000} and p.min_output_tokens() == 16000
    assert OpenAIProvider("gpt-4.1").sampling_params(2000) == {"max_completion_tokens": 2000, "temperature": 0.0}
    # Gemini: /models lists "models/<id>"; Gemini 3 without temperature
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(OpenAICompatibleProvider, "model_ids", lambda self: ["models/gemini-3.5-flash"])
    g = GeminiProvider("gemini-3.5-flash")
    assert g.configured()[0] and g.model_ids() == ["gemini-3.5-flash"]
    assert g.sampling_params(2000) == {"max_tokens": 2000} and g.min_output_tokens() == 16000
    assert GeminiProvider("gemini-2.0-flash").sampling_params(100) == {"max_tokens": 100, "temperature": 0.0}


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
