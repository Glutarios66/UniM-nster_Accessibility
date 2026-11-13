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
        if "classify one figure" in sysmsg:  # D32: no long description in these tests
            return {"kind": "simple", "header_bottom": 0, "confidence": 0.9}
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
            state.setdefault("page_users", []).append(user)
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
    assert {c["purpose"] for c in calls} == {"structure_refine", "alt_text", "longdesc_kind", "semantic_eval"}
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
    assert "Document language: de" in state["page_users"][0]  # D29: alt texts in the document language
    assert any(d["rule"] == "vlm.prompt_language" and d["outcome"].startswith("de") for d in decisions)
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


def _logo_pdf(path, lang="de"):
    """Page with one complex vector path (an outlined logo: many curve segments) and some body text."""
    import pikepdf
    pdf = pikepdf.new()
    curves = " ".join(f"{100 + i * 4} {700 + (i % 5) * 15} {104 + i * 4} {760 - (i % 3) * 10} {108 + i * 4} "
                      f"{700 + (i % 4) * 20} c" for i in range(30))  # about 125 x 60 pt (> 2500 pt²)
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    body = (f"q 0 0 0.6 rg 100 700 m {curves} h f Q "
            "BT /F1 12 Tf 72 600 Td (Willkommen an der Universitaet. Hier beginnt der Text der Broschuere.) Tj ET").encode()
    pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                     Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                                                     Contents=pdf.make_stream(body))))
    pdf.Root.Lang = pikepdf.String(lang)
    pdf.save(path)
    return path


@pytest.mark.parametrize("decorative,expect_figure", [(False, True), (True, False)])
def test_vector_logo_candidate_needs_vlm_confirmation(tmp_path, monkeypatch, genai_env, svc, decorative, expect_figure):
    """A single complex path is a Figure only if the VLM gives an alt text and does not call it decorative;
    otherwise it stays the artifact it was before candidates existed."""
    def respond(body):
        sysmsg = _system_text(body)
        if "alternative text for figures" in sysmsg:
            return {"decorative": decorative, "alt_text": "" if decorative else "Logo der Universität",
                    "figure_type": "logo", "confidence": 0.9, "rationale": "logo"}
        if "rule-based analyser" in sysmsg:
            return {"blocks": [], "page_orders": [], "notes": ""}
        raise AssertionError("unexpected prompt")
    with FakeAnthropic(respond) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(_logo_pdf(tmp_path / f"logo_{decorative}.pdf"), "hybrid", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    from pdfa11y.devtools.inspect import structure_tree
    tree = json.dumps(structure_tree(rs.output_pdf))
    assert ("Logo der Universit" in tree) == expect_figure
    assert ('"Figure"' in tree) == expect_figure
    run = svc.get_run(rs.run_id)
    assert any(d["rule"] == "genai.logo_candidate.reject" for d in run["decisions"]) == (not expect_figure)


def test_vector_logo_candidate_not_created_without_vlm(tmp_path, svc):
    """baseline: no VLM can confirm, so a complex single path stays an artifact (no Figure without alt text)."""
    rs = svc.process_file(_logo_pdf(tmp_path / "logo_base.pdf"), "baseline", {"no_cache": True})
    from pdfa11y.devtools.inspect import structure_tree
    assert '"Figure"' not in json.dumps(structure_tree(rs.output_pdf))


def test_vector_figures_reserve_their_content(tmp_path, svc):
    """Regression (2026-11-11): detect_figures must reserve a vector cluster's graphics and label text (otherwise the
    label also became a P: "content owned by both"), and a logo candidate's graphics only (its text stays a P)."""
    import pikepdf
    from pathlib import Path
    from pdfa11y.adapters.structure.rule_based import RuleBasedStructure, RuleStructureParams, _Analyzer
    from pdfa11y.ir.io import load_ir
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    shapes = " ".join(f"0.9 0.5 0.1 rg {100 + k * 30} 640 25 25 re f" for k in range(5))
    curves = " ".join(f"{100 + i * 4} {300 + (i % 5) * 15} {104 + i * 4} {360 - (i % 3) * 10} {108 + i * 4} "
                      f"{300 + (i % 4) * 20} c" for i in range(30))
    body = (f"q {shapes} Q BT /F1 9 Tf 110 648 Td (Studienberatung) Tj ET "
            f"q 0 0 0.6 rg 100 300 m {curves} h f Q BT /F1 9 Tf 110 330 Td (Logo) Tj ET "
            "BT /F1 12 Tf 72 500 Td (Hier beginnt der Text der Seite mit einem ganzen Satz.) Tj ET").encode()
    pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                     Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                                                     Contents=pdf.make_stream(body))))
    src = tmp_path / "figs.pdf"
    pdf.save(src)
    rs = svc.process_file(src, "baseline", {"no_cache": True})
    assert rs.status in ("succeeded", "partial"), rs.error
    snap = sorted(Path(rs.run_dir, "snapshots").glob("*layout*.json"))[0]
    ir = load_ir(snap)

    class Ctx:
        working_pdf, work_dir, shared, settings, ai = src, tmp_path, {}, None, None
    a = _Analyzer(ir, Ctx(), RuleStructureParams(vector_logo_candidates=True), RuleBasedStructure())
    figs = a.detect_figures()[0]
    cluster = next(f for f in figs if f["rule"] == "rule:vector-cluster-figure")
    cand = next(f for f in figs if f["rule"] == "rule:vector-logo-candidate")
    assert cluster["spans"] and all(s.id in a.consumed_spans for s in cluster["spans"])
    assert all(g.id in a.consumed_graphics for g in cluster["graphics"] + cand["graphics"])
    logo_text = [s for s in ir.pages[0].spans if s.text == "Logo"]
    assert logo_text and not cand["spans"] and all(s.id not in a.consumed_spans for s in logo_text)


def test_vector_cluster_figure_owns_its_label_once(tmp_path, svc):
    """Regression (2026-11-11): a vector cluster Figure (>= 4 paths) with a short label inside must reserve its
    graphics and label text; otherwise the label also became a P (IR validation: content owned twice)."""
    import pikepdf
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    shapes = " ".join(f"0.9 0.5 0.1 rg {100 + k * 30} 640 25 25 re f" for k in range(5))
    body = (f"q {shapes} Q BT /F1 9 Tf 110 648 Td (Studienberatung) Tj ET "
            "BT /F1 12 Tf 72 500 Td (Hier beginnt der Text der Seite mit einem ganzen Satz.) Tj ET").encode()
    pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                     Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                                                     Contents=pdf.make_stream(body))))
    pdf.Root.Lang = pikepdf.String("de")
    src = tmp_path / "cluster.pdf"
    pdf.save(src)
    rs = svc.process_file(src, "baseline", {"no_cache": True})
    assert rs.status in ("succeeded", "partial") and rs.output_pdf is not None, rs.error
    from pdfa11y.devtools.inspect import structure_tree
    assert '"Figure"' in json.dumps(structure_tree(rs.output_pdf))


def test_vector_logo_candidate_not_over_photos(tmp_path, svc):
    """Regression (lehrreich p. 27): a decorative shape behind photos is no logo candidate - the VLM crop would show
    the photos and the alt text would describe them."""
    import pikepdf
    from pathlib import Path
    from pdfa11y.adapters.structure.rule_based import RuleBasedStructure, RuleStructureParams, _Analyzer
    from pdfa11y.ir.io import load_ir
    pdf = pikepdf.new()
    img = pdf.make_stream(b"\x80" * (20 * 20 * 3), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=20,
                          Height=20, ColorSpace=pikepdf.Name.DeviceRGB, BitsPerComponent=8)
    curves = " ".join(f"{100 + i * 4} {300 + (i % 5) * 15} {104 + i * 4} {360 - (i % 3) * 10} {108 + i * 4} "
                      f"{300 + (i % 4) * 20} c" for i in range(30))
    body = f"q 1 0.8 0.9 rg 100 300 m {curves} h f Q q 60 0 0 60 120 305 cm /Im0 Do Q".encode()
    pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                     Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=img)),
                                                     Contents=pdf.make_stream(body))))
    src = tmp_path / "shape_photo.pdf"
    pdf.save(src)
    rs = svc.process_file(src, "baseline", {"no_cache": True})
    ir = load_ir(sorted(Path(rs.run_dir, "snapshots").glob("*layout*.json"))[0])

    class Ctx:
        working_pdf, work_dir, shared, settings, ai = src, tmp_path, {}, None, None
    figs = _Analyzer(ir, Ctx(), RuleStructureParams(vector_logo_candidates=True), RuleBasedStructure()).detect_figures()
    assert not any(f["rule"] == "rule:vector-logo-candidate" for f in figs.get(0, []))


# ---------------------------------------------------------------------------
# D29: language of generated alt text
# ---------------------------------------------------------------------------

EN_ALT = "Round blue emblem of the university with a stylised building and the name written underneath."
DE_ALT = "Rundes blaues Emblem der Universität mit einem stilisierten Gebäude und dem Namen darunter."


def test_alt_language_mismatch_detection():
    from pdfa11y.adapters.enrich.langdetect import alt_language_mismatch
    found = alt_language_mismatch(EN_ALT, "de-DE")
    assert found is not None and found[0] == "en" and found[1] >= 0.9
    assert alt_language_mismatch(DE_ALT, "de") is None
    assert alt_language_mismatch(EN_ALT, "en-US") is None
    assert alt_language_mismatch("Logo of Münster", "de") is None  # fewer than 4 words: not judged
    assert alt_language_mismatch(EN_ALT, None) is None  # unknown document language: not judged


def test_prompt_language_prefers_catalog_then_detection():
    from types import SimpleNamespace as NS

    from pdfa11y.adapters.enrich.langdetect import prompt_language
    text = "Die Universität begrüßt alle neuen Studierenden und wünscht einen guten Start in das Studium."
    pages = [NS(lines=[NS(text=text)])]
    assert prompt_language(NS(metadata=NS(lang="en-GB", lang_source="catalog"), pages=pages)) == ("en-GB", "catalog")
    lang, src = prompt_language(NS(metadata=NS(lang=None, lang_source=None), pages=pages))
    assert lang == "de" and src.startswith("detected:")
    assert prompt_language(NS(metadata=NS(lang=None, lang_source=None), pages=[])) == (None, "unknown")


@pytest.mark.parametrize("translation,expect", [(DE_ALT, "translated"), (EN_ALT, "kept_with_lang")])
def test_alt_text_in_other_language_is_translated_or_tagged(tmp_path, monkeypatch, genai_env, svc, translation, expect):
    """An English alt text in a German document gets one translation request; a translation that is still English
    is not used, and the Figure gets /Lang en instead."""
    seen = []

    def respond(body):
        sysmsg = _system_text(body)
        if "alternative text for figures" in sysmsg:
            return {"decorative": False, "alt_text": EN_ALT, "figure_type": "logo", "confidence": 0.9, "rationale": "logo"}
        if "translate the alternative text" in sysmsg:
            seen.append(body["messages"][0]["content"][-1]["text"])
            return {"alt_text": translation}
        if "rule-based analyser" in sysmsg:
            return {"blocks": [], "page_orders": [], "notes": ""}
        raise AssertionError("unexpected prompt")
    with FakeAnthropic(respond) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(_logo_pdf(tmp_path / f"lang_{expect}.pdf"), "hybrid", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    assert len(seen) == 1 and "Requested language: de" in seen[0] and EN_ALT in seen[0]
    run = svc.get_run(rs.run_id)
    d = [x for x in run["decisions"] if x["rule"] == "genai.alt.language"]
    assert len(d) == 1 and d[0]["outcome"] == expect
    alt, lang = _single_figure(rs.output_pdf)
    if expect == "translated":
        assert alt == DE_ALT and lang is None
    else:
        assert alt == EN_ALT and str(lang) == "en"


def _single_figure(path):
    """(/Alt, /Lang or None) of the only Figure in the structure tree."""
    import pikepdf
    with pikepdf.open(path) as pdf:
        figs = []

        def walk(e, depth=0):
            if depth > 40:
                return
            if str(e.get("/S")) == "/Figure":
                figs.append(e)
            k = e.get("/K")
            for c in (list(k) if isinstance(k, pikepdf.Array) else [k]):
                if isinstance(c, pikepdf.Dictionary) and "/S" in c:
                    walk(c, depth + 1)
        walk(pdf.Root.StructTreeRoot)
        assert len(figs) == 1
        lang = figs[0].get("/Lang")
        return str(figs[0].get("/Alt")), (str(lang) if lang is not None else None)


def test_alt_text_in_page_language_is_not_translated_to_a_wrong_catalog_lang(tmp_path, monkeypatch, genai_env, svc):
    """Catalog /Lang en, German page text, German alt text: the alt text is right, the /Lang is not. No translation
    request; the Figure gets /Lang de."""
    calls = []

    def respond(body):
        sysmsg = _system_text(body)
        if "alternative text for figures" in sysmsg:
            return {"decorative": False, "alt_text": DE_ALT, "figure_type": "logo", "confidence": 0.9, "rationale": "logo"}
        if "translate the alternative text" in sysmsg:
            calls.append(1)
            return {"alt_text": EN_ALT}
        if "rule-based analyser" in sysmsg:
            return {"blocks": [], "page_orders": [], "notes": ""}
        raise AssertionError("unexpected prompt")
    with FakeAnthropic(respond) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(_logo_pdf(tmp_path / "wrong_catalog.pdf", lang="en"), "hybrid", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    assert calls == []
    assert _single_figure(rs.output_pdf) == (DE_ALT, "de")
    d = [x for x in svc.get_run(rs.run_id)["decisions"] if x["rule"] == "genai.alt.language"]
    assert len(d) == 1 and d[0]["outcome"] == "kept_with_lang"


# ---------------------------------------------------------------------------
# D31: LLM table structure behind drawn cues
# ---------------------------------------------------------------------------

def _table_pdf(path, rules: bool):
    """A 4x2 table (header + 3 rows) set as plain text; with ``rules`` horizontal lines span the table."""
    import pikepdf
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    rows = [("Sensor", "Status"), ("Alpha", "OK"), ("Beta", "CHECK"), ("Gamma", "MISSING")]
    body = ["BT /F1 11 Tf 72 760 Td (Measurements of the test sensors are listed below for reference.) Tj ET"]
    for k, (a, b) in enumerate(rows):
        y = 700 - k * 24
        body.append(f"BT /F1 11 Tf 80 {y} Td ({a}) Tj ET BT /F1 11 Tf 330 {y} Td ({b}) Tj ET")
        if rules:
            body.append(f"0.5 w 72 {y - 7} m 520 {y - 7} l S")
    pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                     Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                                                     Contents=pdf.make_stream(" ".join(body).encode()))))
    pdf.Root.Lang = pikepdf.String("en")
    pdf.save(path)
    return path


def _table_responder(calls, bad_id=False, header_rows=1, words=("Sensor", "Status", "Alpha", "OK", "Beta", "CHECK",
                                                                 "Gamma", "MISSING")):
    """Groups the segments of the page into rows by their y position: one table, first row header."""
    def respond(body):
        sysmsg = _system_text(body)
        user = body["messages"][0]["content"][-1]["text"]
        if "DATA TABLES" in sysmsg:
            calls.append(user)
            segs = []
            for ln in user.split("\n"):
                m = re.match(r"(s\d+) \| \[(\d+), (\d+), (\d+), (\d+)\] \| (.*)", ln)
                if m and m.group(6) in words:
                    segs.append((int(m.group(3)), int(m.group(2)), m.group(1)))
            rows: dict = {}
            for y, x, sid in sorted(segs):
                rows.setdefault(round(y / 10), []).append((x, sid))
            out = [{"cells": [{"ids": [sid], "header": k < header_rows, "colspan": 1, "rowspan": 1}
                              for _, sid in sorted(cells)]} for k, (_, cells) in enumerate(sorted(rows.items()))]
            if bad_id and out:
                out[0]["cells"][0]["ids"] = ["s999"]
            return {"tables": [{"confidence": 0.95, "rows": out}] if out else []}
        if "rule-based analyser" in sysmsg:
            return {"blocks": [], "page_orders": [], "notes": ""}
        if "alternative text for figures" in sysmsg:
            return {"decorative": True, "alt_text": "", "figure_type": "none", "confidence": 0.9, "rationale": "-"}
        raise AssertionError("unexpected prompt")
    return respond


def _tables_in(path):
    from pdfa11y.devtools.inspect import structure_tree
    tree = json.dumps(structure_tree(path))
    return tree.count('"role": "Table"'), tree


def _hybrid_without_cue_first(tmp_path):
    """hybrid with genai_tables(cue_first: false): every side-by-side page is sent (pre-2026-11-13 behaviour)."""
    import yaml
    from pdfa11y.pipeline.config import load_pipeline
    cfg = load_pipeline("hybrid").model_dump(mode="json", exclude_none=True)
    for st in cfg["steps"]:
        if st["adapter"] == "genai_tables":
            st["params"] = {**(st.get("params") or {}), "cue_first": False}
    cfg["name"] = "hybrid_no_cue_first"
    p = tmp_path / "hybrid_no_cue_first.yaml"
    p.write_text(yaml.safe_dump(cfg, sort_keys=False))
    return str(p)


@pytest.mark.parametrize("rules,bad_id,cue_first,expect", [(True, False, True, "accepted"),
                                                           (False, False, True, "not sent"),
                                                           (False, False, False, "rejected"),
                                                           (True, True, True, "rejected")])
def test_genai_tables_need_a_drawn_cue_and_valid_ids(tmp_path, monkeypatch, genai_env, svc, rules, bad_id, cue_first,
                                                     expect):
    """Without a ruling line the page is not sent at all (cue first); with cue_first off it is sent and the
    proposal is rejected after the call for the same reason."""
    calls: list = []
    pipeline = "hybrid" if cue_first else _hybrid_without_cue_first(tmp_path)
    with FakeAnthropic(_table_responder(calls, bad_id)) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(_table_pdf(tmp_path / f"t_{rules}_{bad_id}_{cue_first}.pdf", rules), pipeline,
                              {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    run = svc.get_run(rs.run_id)
    d = [x for x in run["decisions"] if x["rule"].startswith("genai.table.")]
    n, tree = _tables_in(rs.output_pdf)
    if expect == "not sent":
        st = next(x for x in run["stages"] if x["adapter"] == "genai_tables")
        assert calls == [] and d == [] and n == 0 and "pages_skipped_no_cue=1" in st["summary"]
        return
    assert calls, "the page was not sent although every row splits into two segments"
    assert d and d[0]["outcome"] == expect, d
    if expect == "accepted":
        assert n == 1 and '"role": "TH"' in tree and tree.count('"role": "TD"') == 6
    else:
        assert n == 0
        assert "no drawn cue" in d[0]["reason"] if not bad_id else "unknown or repeated" in d[0]["reason"]


def _grid_pdf(path):
    """A fully ruled 3x3 grid (found by the rules) whose second row is a header row too (units)."""
    import pikepdf
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    rows = [("Name", "Mean", "Spread"), ("Unit", "cm", "mm"), ("Alpha", "12", "3")]
    xs, top, h = [72, 232, 392, 552], 720, 30
    body = []
    for k, row in enumerate(rows):
        for j, txt in enumerate(row):
            body.append(f"BT /F1 11 Tf {xs[j] + 8} {top - (k + 1) * h + 10} Td ({txt}) Tj ET")
    for k in range(len(rows) + 1):
        body.append(f"0.5 w {xs[0]} {top - k * h} m {xs[-1]} {top - k * h} l S")
    for x in xs:
        body.append(f"0.5 w {x} {top} m {x} {top - len(rows) * h} l S")
    pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 612, 842],
                                                     Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                                                     Contents=pdf.make_stream(" ".join(body).encode()))))
    pdf.Root.Lang = pikepdf.String("en")
    pdf.save(path)
    return path


def test_genai_tables_revise_headers_of_an_existing_table(tmp_path, monkeypatch, genai_env, svc):
    """The rules tag only the first row as header; the proposal (same text, same rows) adds the unit row."""
    calls: list = []
    words = ("Name", "Mean", "Spread", "Unit", "cm", "mm", "Alpha", "12", "3")
    with FakeAnthropic(_table_responder(calls, header_rows=2, words=words)) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(_grid_pdf(tmp_path / "grid.pdf"), "hybrid", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    d = [x for x in svc.get_run(rs.run_id)["decisions"] if x["rule"].startswith("genai.table.")]
    assert [x["outcome"] for x in d] == ["replaced"], d
    n, tree = _tables_in(rs.output_pdf)
    assert n == 1 and tree.count('"role": "TH"') == 6 and tree.count('"role": "TD"') == 3


# ---------------------------------------------------------------------------
# D32: long descriptions of complex figures from two agreeing readings
# ---------------------------------------------------------------------------

def test_long_description_agreement_rules():
    from pdfa11y.adapters.ai.long_description import (
        ChartFact, FlowEdge, GridField, GridRow, agree_chart, agree_flow, agree_grid, same, strips)
    assert same("21.4 %", "21,4%") and same("WP1a", "wp1a") and not same("2. Jahr Q4", "3. Jahr Q2")
    a = [GridRow(label="WP1", fields=[GridField(name="Ende", value="3. Jahr Q2"), GridField(name="PI", value="WWU")]),
         GridRow(label="WP2d", fields=[GridField(name="Ende", value="1. Jahr Q3")])]  # invented row
    b = [GridRow(label="WP1", fields=[GridField(name="Ende", value="2. Jahr Q4"), GridField(name="PI", value="WWU")])]
    kept, dropped = agree_grid(a, b)
    assert kept == [("WP1", [GridField(name="PI", value="WWU")])] and dropped == 2
    k2, d2 = agree_chart([ChartFact(series="", category="Q1", value="10"), ChartFact(series="", category="Q2", value="20")],
                         [ChartFact(series="", category="Q1", value="10.0"), ChartFact(series="", category="Q2", value="25")])
    assert [f.category for f in k2] == ["Q1"] and d2 == 1
    k3, _ = agree_flow([FlowEdge(source="A", target="B", directed=True)], [FlowEdge(source="A", target="B", directed=False)])
    assert k3 and k3[0].directed is False  # an arrow counts only if both readings saw it
    from pdfa11y.adapters.ai.long_description import FlowNode, agree_nodes
    kn, dn = agree_nodes([FlowNode(name="WP6", text="Management; PI: Wolters"), FlowNode(name="WP7", text="x")],
                         [FlowNode(name="WP6", text="Management; PI: Wolters")])
    assert [n.name for n in kn] == ["WP6"] and dn == 1  # a box without arrows is kept when both readings see it
    import io

    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (200, 400), "white").save(buf, "PNG")
    parts = strips(buf.getvalue(), 4, header_bottom=100)
    assert len(parts) == 4 and all(Image.open(io.BytesIO(p)).height > 40 for p in parts)


def test_long_description_keeps_only_agreed_chart_values(fixtures_dir, monkeypatch, genai_env, svc):
    """Two chart readings that differ in one value: only the agreed values are appended to the alt text."""
    reads = {"n": 0}

    def respond(body):
        sysmsg = _system_text(body)
        if "alternative text for figures" in sysmsg:
            return {"decorative": False, "alt_text": "Bar chart of documents per quarter; values rise, then fall.",
                    "figure_type": "bar chart", "confidence": 0.9, "rationale": "bars"}
        if "classify one figure" in sysmsg:
            return {"kind": "chart", "header_bottom": 0, "confidence": 0.9}
        if "read the data of one chart" in sysmsg:
            reads["n"] += 1
            q4 = "40" if reads["n"] == 1 else "45"
            return {"facts": [{"series": "", "category": "Q1", "value": "10"},
                              {"series": "", "category": "Q2", "value": "30"},
                              {"series": "", "category": "Q3", "value": "50"},
                              {"series": "", "category": "Q4", "value": q4}]}
        if "DATA TABLES" in sysmsg:
            return {"tables": []}
        if "rule-based analyser" in sysmsg:
            return {"blocks": [], "page_orders": [], "notes": ""}
        raise AssertionError("unexpected prompt")
    with FakeAnthropic(respond) as fake:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
        rs = svc.process_file(fixtures_dir / "pilot" / "report_figure.pdf", "hybrid", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    assert reads["n"] == 2
    run = svc.get_run(rs.run_id)
    d = [x for x in run["decisions"] if x["rule"] == "genai.long_description.add"]
    assert len(d) == 1 and d[0]["outcome"] == "chart" and "3 facts" in d[0]["reason"]
    from pdfa11y.devtools.inspect import structure_tree
    tree = json.dumps(structure_tree(rs.output_pdf))
    assert "Details: Q1: 10. Q2: 30. Q3: 50. Further details could not be read reliably." in tree
    assert "Q4: 4" not in tree
