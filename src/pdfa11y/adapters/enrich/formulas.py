"""Mathematical formulas: detect, recognise (LaTeX), speak (/Alt), MathML; formula labels become Captions.

Each sub-function uses the tool that measured best in technology test T9 (GPT.pdf, page 6):

=====================  =======================================  ===========================================
sub-function           default                                  alternatives
=====================  =======================================  ===========================================
detect formula boxes   PP-DocLayout_plus-L (5/5)                ``structure``: formula regions of the
                                                                structure stage (docling, paddle_layout, ...)
LaTeX                  VLM via the AI gateway (gemma-4: 5/5)    ``pp_formulanet`` (local, 4/5)
cross-check            PP-FormulaNet next to the VLM            off (hybrid since D50: off)
spoken text (/Alt)     VLM (5/5)                                deterministic ``latex_speech`` (review flag)
MathML                 latex2mathml (UA-2: associated file)     -
=====================  =======================================  ===========================================

Formula boxes are matched to IR elements (an image Figure, or text elements lying completely inside the box);
the elements become ``Formula`` with /Alt = spoken text and the LaTeX/MathML as attributes. Equation labels
right of the formula ("(1) Einstein relation") are moved into a ``Caption`` of the formula (ISO/TS 32005).
Without a VLM, or if it fails, the local recogniser and the deterministic speech are used and flagged for review.
Detection runs only on candidate pages (D45), narrowed by D50: Figures that render mostly non-white (photos) and
pages whose only math characters are arrows are left out.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal, Optional

from pydantic import BaseModel

from pdfa11y.adapters.enrich.latex_speech import latex_to_speech
from pdfa11y.infrastructure.capabilities import get_capability
from pdfa11y.ir.models import BBox, ContentRef, DocumentIR, Element, Evidence, Provenance, Role, Severity
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

LABEL = re.compile(r"^\(\s*\d+[a-z]?\s*\)")
# fonts whose glyphs are formula operators (D51 matching only; the router keeps its own MATH_FONT_RE)
OPERATOR_FONT = re.compile(r"math|(?:^|\+)(?:CMSY|CMMI|CMEX|MSBM|MSAM)", re.I)
TEXT_ROLES = {Role.P, Role.LBODY, Role.LBL, Role.H1, Role.H2, Role.H3, Role.H4, Role.H5, Role.H6, Role.CAPTION}


class FormulaParams(AdapterParams):
    detector: Literal["pp_doclayout", "structure"] = "pp_doclayout"
    recognizer: Literal["vlm", "pp_formulanet"] = "vlm"
    cross_check: bool = True          # with recognizer=vlm: also run PP-FormulaNet and compare
    speech: Literal["auto", "vlm", "rules"] = "auto"  # auto: VLM text if the VLM ran, else rules
    min_overlap: float = 0.6          # share of the element (Figure) area inside the formula box
    attach_labels: bool = True
    inline: bool = True               # formula runs inside a paragraph -> Formula child of the paragraph
    inline_min_conf: float = 0.75     # detector confidence for inline formulas (chemical notation scores lower)
    # D51: a word belongs to an inline formula if its centre lies within 35 % of the box height around the box (glyph
    # boxes of operators often reach below the detected box), and words of the same line that the content stream
    # draws later (e.g. "+" from another font) are taken along. False = the D24 rule (1 pt, contiguous run only).
    inline_tolerant: bool = True
    max_formulas: int = 200
    layout_conf: float = 0.5
    dpi: int = 300
    timeout_s: int = 1800
    candidate_pages_only: bool = True  # PP-DocLayout only on pages with a figure, a math font or a math character (D45)
    # D50: narrower candidate pages. A Figure counts only if its rendered area is at least this white (formula images
    # are dark glyphs on white; photos are not), and arrows (↑ ← →) alone do not make a page a candidate.
    # 0 / False = the D45 rule (every Figure, every math character).
    photo_white_min: float = 0.5
    skip_arrow_only: bool = True


def _math_char(ch: str) -> bool:
    """Math operators outside ASCII (∑ √ ≤ ×), Greek letters, super-/subscripts and math alphanumerics. ASCII + = < >
    are left out: ordinary text uses them on almost every page."""
    if ord(ch) < 128:
        return False
    if unicodedata.category(ch) == "Sm":
        return True
    name = unicodedata.name(ch, "")
    return any(k in name for k in ("GREEK", "SUPERSCRIPT", "SUBSCRIPT", "MATHEMATICAL"))


def _candidate_char(ch: str, skip_arrows: bool) -> bool:
    return _math_char(ch) and not (skip_arrows and "ARROW" in unicodedata.name(ch, ""))


def figure_white_share(pdf, figures: list[Element], dpi: int = 72) -> dict[str, float]:
    """Share of near-white pixels (all channels > 230) inside each Figure box, rendered at ``dpi``. Pages are rendered
    once each; a Figure that cannot be rendered gets 1.0 (kept as a candidate)."""
    out: dict[str, float] = {}
    try:
        import pypdfium2 as pdfium
        from PIL import ImageChops
        doc = pdfium.PdfDocument(str(pdf))
    except Exception:  # noqa: BLE001 - no renderer: keep every Figure (the D45 rule)
        return {e.id: 1.0 for e in figures}
    by_page: dict[int, list[Element]] = {}
    for e in figures:
        by_page.setdefault(e.pages[0], []).append(e)
    sc = dpi / 72
    for pg, elems in by_page.items():
        try:
            page = doc[pg]
            _, h = page.get_size()
            r, g, b_ = page.render(scale=sc).to_pil().convert("RGB").split()
            darkest = ImageChops.darker(ImageChops.darker(r, g), b_)  # per pixel the darkest channel
        except Exception:  # noqa: BLE001 - page not renderable: keep its Figures
            out.update({e.id: 1.0 for e in elems})
            continue
        W, H = darkest.size
        for e in elems:
            b = e.bbox
            box = (max(0, b.x0 * sc), max(0, (h - b.y1) * sc), min(W, b.x1 * sc), min(H, (h - b.y0) * sc))
            if box[2] - box[0] < 1 or box[3] - box[1] < 1:  # Figure outside the visible page: keep it (D45 rule)
                out[e.id] = 1.0
                continue
            crop = darkest.crop(box)
            out[e.id] = sum(crop.histogram()[231:]) / (crop.width * crop.height)
    return out


def formula_candidate_pages(ir: DocumentIR, pdf=None, photo_white_min: float = 0.0,
                            skip_arrows: bool = False) -> list[int]:
    """Pages where a formula box can be matched: a Figure (an image of an equation) or text in a math font or with a
    math character (an inline formula). Checked 2026-11-16: every page with a matched formula in GPT.pdf and
    arXiv:1706.03762 is a candidate (D45).

    D50 narrows this: with ``photo_white_min`` > 0 and a ``pdf`` to render, a Figure counts only if at least that share
    of its area is white (photos and coloured illustrations are left out); with ``skip_arrows``, arrows alone do not
    count as math characters. The defaults keep the D45 rule."""
    from pdfa11y.pipeline.router import MATH_FONT_RE
    figs = [e for e in ir.elements.values() if e.role == Role.FIGURE and e.pages]
    if photo_white_min > 0 and pdf is not None:
        share = figure_white_share(pdf, [e for e in figs if e.bbox is not None])
        figs = [e for e in figs if share.get(e.id, 1.0) >= photo_white_min]
    out = {p for e in figs for p in e.pages}
    for p in ir.pages:
        if p.index not in out and any(MATH_FONT_RE.search(s.font_name or "")
                                      or any(_candidate_char(c, skip_arrows) for c in s.text) for s in p.spans):
            out.add(p.index)
    return sorted(out)


class _VlmOut(BaseModel):
    is_formula: bool
    latex: str
    spoken: str
    confidence: float = 0.0


def norm_latex(s: str) -> str:
    """Normalised LaTeX for the cross-check (spacing, braces, style wrappers ignored)."""
    s = s.strip().strip("$")
    s = re.sub(r"\\[,;:! ]", "", s)
    s = re.sub(r"\\(displaystyle|textstyle|limits|left|right|quad|qquad)(?![a-zA-Z])", "", s)
    s = re.sub(r"\\begin\{array\}\{[a-z]*\}(.*)\\end\{array\}", r"\1", s)
    s = re.sub(r"\\(mathrm|mathit|operatorname\*?|text|mathbf|mathsf)\s*\{([^{}]*)\}",
               lambda m: ("\\" + m.group(2).replace(" ", "")) if m.group(2).replace(" ", "") in
               ("det", "sin", "cos", "tan", "log", "ln", "exp", "lim") else m.group(2), s)
    s = re.sub(r"\\[dt]frac", r"\\frac", s)
    s = re.sub(r"\\(mid|vert)(?![a-zA-Z])", "|", s)
    return re.sub(r"[\s{}]", "", s)


def fix_json_escapes(s: str) -> str:
    """LaTeX that lost a backslash to a JSON escape: form feed in "\\frac", tab in "\\text", backspace, CR."""
    return s.replace("\x0c", "\\f").replace("\t", "\\t").replace("\x08", "\\b").replace("\r", "\\r")


def to_mathml(latex: str) -> Optional[str]:
    try:
        import latex2mathml.converter as l2m
        return l2m.convert(latex, display="block")
    except Exception:  # noqa: BLE001 - unsupported LaTeX: no MathML, the Alt text still applies
        return None


def _overlap(a: BBox, b: BBox) -> float:
    """Share of a's area inside b."""
    return a.intersection_area(b) / max(a.area, 1e-6)


class FormulaRecognition(StageAdapter):
    name = "formula_recognition"
    stage = Stage.ENRICH
    version = "1.1"  # 1.1: narrower candidate pages (D50)
    description = ("Formulas: PP-DocLayout detection, LaTeX by VLM (cross-checked with PP-FormulaNet) or "
                   "PP-FormulaNet alone, spoken /Alt, MathML (UA-2 associated file), labels as Caption.")
    Params = FormulaParams

    def prov(self, method: str, model: Optional[str] = None) -> Provenance:
        return Provenance(stage="enrich", adapter=self.name, adapter_version=self.version, method=method, model=model)

    # -- detection -----------------------------------------------------------------------------------------------
    @staticmethod
    def candidate_pages(ir: DocumentIR, ctx, params: FormulaParams) -> list[int]:
        return formula_candidate_pages(ir, ctx.working_pdf, params.photo_white_min, params.skip_arrow_only)

    def _detect(self, ir: DocumentIR, ctx, params: FormulaParams) -> dict[int, list[tuple[BBox, float]]]:
        if params.detector == "structure":
            out: dict[int, list[tuple[BBox, float]]] = {}
            for e in ir.elements.values():
                if e.attributes.get("region_role") == "formula" and e.bbox is not None and e.pages:
                    out.setdefault(e.pages[0], []).append((e.bbox, e.confidence))
            return out
        from pdfa11y.adapters.ocr.external_ocr import PADDLE_CMD, paddle_env
        from pdfa11y.adapters.structure.external import _run_isolated
        args = [str(ctx.working_pdf), "layout", "PP-DocLayout_plus-L", str(params.layout_conf)]
        if params.candidate_pages_only:
            pages = ctx.shared.pop("formula_candidate_pages", None)  # computed once by run()
            pages = self.candidate_pages(ir, ctx, params) if pages is None else pages
            if not pages:
                return {}
            args.append(",".join(str(p) for p in pages))
        data = _run_isolated("PDFA11Y_PADDLE_CMD", PADDLE_CMD, "paddle_runner.py", args, params.timeout_s,
                             env=paddle_env(ctx))
        out = {}
        for k, regs in (data.get("pages") or {}).items():
            for r in regs:
                if r["role"] == "formula":
                    b = r["bbox"]
                    out.setdefault(int(k), []).append((BBox(x0=min(b[0], b[2]), y0=min(b[1], b[3]),
                                                            x1=max(b[0], b[2]), y1=max(b[1], b[3])),
                                                       float(r.get("confidence") or 0.5)))
        return out

    # -- matching ------------------------------------------------------------------------------------------------
    def _match(self, ir: DocumentIR, page: int, box: BBox, conf: float, params: FormulaParams,
               taken: set[str]) -> Optional[Element]:
        spans = ir.span_index()
        cands = []
        for e in ir.elements.values():
            if e.id in taken or not e.pages or e.pages[0] != page or e.bbox is None or e.children:
                continue
            # an image Figure: mostly inside the box, or the box (the formula ink) lies inside the image (white margins)
            inside = _overlap(e.bbox, box) >= params.min_overlap and _overlap(box, e.bbox) >= 0.3
            contains = _overlap(box, e.bbox) >= 0.85 and _overlap(e.bbox, box) >= 0.3
            if e.role == Role.FIGURE and (inside or contains):
                cands.append((0, -e.bbox.area, e))
            elif e.role in TEXT_ROLES:
                sb = [spans[r.ref_id].bbox for r in e.content if r.kind == "span" and r.ref_id in spans]
                if sb and all(_overlap(b, box) >= 0.8 for b in sb):
                    cands.append((1, -e.bbox.area, e))
        if cands:
            cands.sort(key=lambda c: (c[0], c[1]))
            return cands[0][2]
        if not params.inline or conf < params.inline_min_conf:
            return None
        # inline formula: a contiguous run of spans of one text element lies inside the box -> Formula child
        for e in ir.elements.values():
            if e.id in taken or not e.pages or e.pages[0] != page or e.role not in TEXT_ROLES:
                continue
            refs = [r for r in e.content if r.kind == "span" and r.ref_id in spans]
            flags = [box.contains_point(spans[r.ref_id].bbox.cx, spans[r.ref_id].bbox.cy, tol=1.0) for r in refs]
            line_of: dict[str, int] = {}
            if params.inline_tolerant and any(flags):
                # D51: words of the same layout line as the words already inside, whose horizontal centre lies in
                # the box, belong to the formula too (operator glyphs whose boxes reach below the detected box)
                line_of = {sid: li for li, ln in enumerate(ir.pages[page].lines) for sid in ln.span_ids}
                core = {line_of.get(refs[i].ref_id) for i, f in enumerate(flags) if f} - {None}
                for i, r in enumerate(refs):
                    s = spans[r.ref_id]
                    b = s.bbox
                    if flags[i] or not (box.x0 - 1.0 <= b.cx <= box.x1 + 1.0):
                        continue
                    v_overlap = max(0.0, min(b.y1, box.y1) - max(b.y0, box.y0)) / max(b.y1 - b.y0, 1e-6)
                    # same layout line, or an operator glyph of a math font whose box is shifted (own layout line)
                    if line_of.get(r.ref_id) in core or (OPERATOR_FONT.search(s.font_name or "") and v_overlap >= 0.15):
                        flags[i] = True
            if not any(flags) or all(flags):
                continue
            idx = [i for i, f in enumerate(flags) if f]
            if idx != list(range(idx[0], idx[-1] + 1)):
                # not contiguous in content order (e.g. "+" of another font drawn after the line and its label):
                # accepted only for one layout line whose words in between lie outside the box, read left to right
                gaps = [i for i in range(idx[0], idx[-1] + 1) if not flags[i]]
                in_band = all(min(spans[refs[i].ref_id].bbox.y1, box.y1) > max(spans[refs[i].ref_id].bbox.y0, box.y0)
                              for i in idx)
                gaps_outside = all(not (box.x0 <= spans[refs[i].ref_id].bbox.cx <= box.x1) for i in gaps)
                if not (params.inline_tolerant and in_band and gaps_outside):
                    continue
                idx = sorted(idx, key=lambda i: spans[refs[i].ref_id].bbox.x0)
            inner = [refs[i] for i in idx]
            child = Element(id=f"{e.id}-fx{len(e.children)}", role=Role.P, parent_id=e.id, content=inner,
                            pages=[page], bbox=BBox.union_all([spans[r.ref_id].bbox for r in inner]),
                            text=" ".join(spans[r.ref_id].text for r in inner), source_adapter=self.name)
            ids = {r.ref_id for r in inner}
            e.content = [r for r in e.content if r.ref_id not in ids]
            e.children.append(child.id)
            ir.elements[child.id] = child
            child.attributes["inline_formula"] = True
            return child
        return None

    # -- recognition ---------------------------------------------------------------------------------------------
    def _pp_formulanet(self, ctx, items: dict[str, tuple[int, BBox]], params: FormulaParams) -> dict[str, str]:
        import json
        import tempfile
        from pathlib import Path
        from pdfa11y.adapters.ocr.external_ocr import PADDLE_CMD, paddle_env
        from pdfa11y.adapters.structure.external import _run_isolated
        cmd = [x if not x.startswith("paddleocr==") else f"paddleocr[doc-parser]=={x.split('==')[1]}" for x in PADDLE_CMD]
        with tempfile.TemporaryDirectory() as td:
            bj = Path(td) / "boxes.json"
            bj.write_text(json.dumps({k: {"page": p, "bbox": [b.x0, b.y0, b.x1, b.y1]} for k, (p, b) in items.items()}))
            data = _run_isolated("PDFA11Y_PADDLE_CMD", cmd, "paddle_runner.py",
                                 [str(ctx.working_pdf), "formula", str(bj), str(params.dpi), "PP-FormulaNet_plus-M"],
                                 params.timeout_s, env=paddle_env(ctx))
        return {k: (v.get("latex") or "") for k, v in (data.get("items") or {}).items()}

    def _vlm(self, ir, ctx, items, params, counts) -> dict[str, _VlmOut]:
        from pdfa11y.adapters.ai import prompts as P
        from pdfa11y.adapters.ai.base import AIBudgetExceeded, AIError, AIImage, AIRequest, AIUnavailable
        from pdfa11y.adapters.ai.render import crop_png, render_page_png
        from pdfa11y.adapters.ai.stage_adapters import _gateway
        gw = _gateway(ctx)
        out: dict[str, _VlmOut] = {}
        renders: dict[int, bytes] = {}
        lang = ir.metadata.lang or "en"
        for k, (pg, b) in items.items():
            page = ir.pages[pg]
            if pg not in renders:
                renders[pg] = render_page_png(ctx.working_pdf, pg, max_px=2400)[0]
            pad = 3.0
            nb = BBox(x0=max(0, b.x0 - pad) / page.width, y0=max(0, 1 - (b.y1 + pad) / page.height),
                      x1=min(page.width, b.x1 + pad) / page.width, y1=min(1, 1 - (b.y0 - pad) / page.height))
            req = AIRequest(purpose="formula", system=P.FORMULA_SYSTEM,
                            user_text=f"Spoken language: {lang}. Transcribe this formula.", schema=P.FORMULA_SCHEMA,
                            images=[AIImage(crop_png(renders[pg], nb), label="Formula:")], max_tokens=1200,
                            prompt_version=P.FORMULA_VERSION)
            try:
                o, resp = gw.call("vlm", req, _VlmOut, stage="enrich")
            except AIUnavailable:
                raise
            except AIBudgetExceeded as exc:
                ir.add_issue("enrich.genai_budget_reached", f"{exc}; remaining formulas use the local recogniser",
                             Severity.WARNING, stage="enrich", requirement_ids=["PER-14"])
                break
            except AIError as exc:
                counts["vlm_errors"] += 1
                ir.add_issue("enrich.formula_vlm_failed", f"{k}: {exc}", Severity.WARNING, stage="enrich",
                             requirement_ids=["PER-14"])
                continue
            o.latex = fix_json_escapes(o.latex)
            out[k] = o
            counts["vlm_model"] = resp.model
        return out

    # -- labels --------------------------------------------------------------------------------------------------
    def _attach_label(self, ir: DocumentIR, f: Element, box: BBox, prov: Provenance, n: int) -> Optional[Element]:
        page = ir.pages[f.pages[0]]
        h = box.y1 - box.y0
        lines = [ln for ln in page.lines
                 if ln.bbox.x0 >= box.x1 - 2 and min(ln.bbox.y1, box.y1) - max(ln.bbox.y0, box.y0) >= 0.5 * ln.bbox.height
                 and abs(ln.bbox.cy - box.cy) <= 0.6 * h and LABEL.match(ln.text.strip())]
        if not lines:
            return None
        ln = min(lines, key=lambda x: x.bbox.x0)
        sids = set(ln.span_ids)
        moved: list[ContentRef] = []
        owners: list[Element] = []
        for e in list(ir.elements.values()):
            if e.id == f.id:
                continue
            keep = [r for r in e.content if not (r.kind == "span" and r.ref_id in sids)]
            if len(keep) != len(e.content):
                moved += [r for r in e.content if r.kind == "span" and r.ref_id in sids]
                e.content = keep
                owners.append(e)
        if not moved:
            return None
        spans = ir.span_index()
        moved.sort(key=lambda r: r.seq)
        parent = ir.elements[f.parent_id] if f.parent_id else ir.elements[ir.root_id]
        cap = Element(id=f"fcap{n}", role=Role.CAPTION, parent_id=parent.id, content=moved, pages=[f.pages[0]],
                      bbox=ln.bbox, text=" ".join(spans[r.ref_id].text for r in moved).strip(), caption_for=f.id,
                      source_adapter=self.name, provenance=[prov], confidence=0.8)
        ir.elements[cap.id] = cap
        parent.children.insert(parent.children.index(f.id) + 1, cap.id)
        f.caption_id = cap.id
        for e in owners:
            e.text = " ".join(spans[r.ref_id].text for r in e.content if r.kind == "span" and r.ref_id in spans).strip()
            _drop_empty(ir, e)
        return cap

    # -- run -----------------------------------------------------------------------------------------------------
    def run(self, ir: Optional[DocumentIR], ctx, params: FormulaParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        counts = {"boxes": 0, "formulas": 0, "unmatched_boxes": 0, "vlm": 0, "local": 0, "agree": 0, "disagree": 0,
                  "not_formula": 0, "mathml": 0, "labels": 0, "vlm_errors": 0}
        if (params.detector == "pp_doclayout" or params.recognizer == "pp_formulanet") and not get_capability("paddleocr").available:
            return StageResult(ir=ir, status=StageStatus.SKIPPED, summary="formula recognition skipped: PaddleOCR is switched off here",
                               counts=counts)
        if params.detector == "pp_doclayout" and params.candidate_pages_only:
            pages = self.candidate_pages(ir, ctx, params)
            counts["layout_pages"] = len(pages)
            ctx.shared["formula_candidate_pages"] = pages
        boxes = self._detect(ir, ctx, params)
        ctx.shared.pop("formula_candidate_pages", None)
        items: dict[str, tuple[int, BBox]] = {}
        elems: dict[str, Element] = {}
        taken: set[str] = set()
        for pg in sorted(boxes):
            for b, conf in sorted(boxes[pg], key=lambda x: -x[0].y1):
                counts["boxes"] += 1
                e = self._match(ir, pg, b, conf, params, taken)
                if e is None:
                    counts["unmatched_boxes"] += 1
                    continue
                k = f"f{len(items) + 1}"
                items[k], elems[k] = (pg, b), e
                taken.add(e.id)
                if len(items) >= params.max_formulas:
                    break
        if not items:
            return StageResult(ir=ir, status=StageStatus.SKIPPED, counts=counts,
                               summary=f"no formula matched ({counts['boxes']} detected boxes)")
        vlm_out: dict[str, _VlmOut] = {}
        use_vlm = params.recognizer == "vlm" or params.speech == "vlm"
        if use_vlm:
            try:
                vlm_out = self._vlm(ir, ctx, items, params, counts)
            except Exception as exc:  # noqa: BLE001 - AIUnavailable etc.: deterministic fallback
                ir.add_issue("enrich.formula_vlm_unavailable", f"VLM not used: {exc}", Severity.INFO, stage="enrich",
                             requirement_ids=["PER-14"])
        local: dict[str, str] = {}
        if params.recognizer == "pp_formulanet" or params.cross_check or len(vlm_out) < len(items):
            local = self._pp_formulanet(ctx, items, params)
        lang = ir.metadata.lang or "en"
        n_cap = 0
        for k, e in elems.items():
            v = vlm_out.get(k)
            if v is not None and not v.is_formula and v.confidence >= 0.7:
                if e.attributes.get("inline_formula"):
                    _merge_back(ir, e)
                counts["not_formula"] += 1
                ir.add_decision(stage="enrich", rule="formula.vlm_not_formula", outcome="kept", reason=v.latex[:80],
                                features={"element": e.id})
                continue
            vlm_latex = _trim(v.latex) if v is not None and _trim(v.latex) else None
            loc_latex = _trim(local.get(k, "")) or None
            latex = vlm_latex if (params.recognizer == "vlm" and vlm_latex) else (loc_latex or vlm_latex)
            if not latex:
                if e.attributes.get("inline_formula"):
                    _merge_back(ir, e)
                continue
            source = "vlm" if latex == vlm_latex else "pp_formulanet"
            counts["vlm" if source == "vlm" else "local"] += 1
            review = source != "vlm"
            check = None
            if vlm_latex and loc_latex:
                check = norm_latex(vlm_latex) == norm_latex(loc_latex)
                counts["agree" if check else "disagree"] += 1
                if not check:
                    review = True
                    ir.add_issue("enrich.formula_disagreement", f"{e.id}: VLM '{vlm_latex[:80]}' vs. PP-FormulaNet "
                                 f"'{loc_latex[:80]}'", Severity.WARNING, stage="enrich", element_id=e.id,
                                 requirement_ids=["PER-14"])
            speak_vlm = v is not None and v.spoken.strip() and params.speech != "rules" and source == "vlm"
            alt = v.spoken.strip() if speak_vlm else latex_to_speech(latex, lang)
            e.role = Role.FORMULA
            e.alt = alt[:1000]
            e.attributes.pop("figure_type", None)
            e.attributes.update({"latex": latex, "formula_source": source, "alt_source": "genai" if speak_vlm else "rules"})
            mm = to_mathml(latex)
            if mm:
                e.attributes["mathml"] = mm
                counts["mathml"] += 1
            if check is not None:
                e.attributes["formula_check"] = {"agree": check, "pp_formulanet": loc_latex, "vlm": vlm_latex}
            e.needs_review = review or not speak_vlm
            e.confidence = (v.confidence if source == "vlm" and v is not None else 0.6) * (1.0 if check is not False else 0.7)
            model = counts.get("vlm_model") if source == "vlm" else "PP-FormulaNet_plus-M"
            e.provenance.append(self.prov(f"formula:{source}" + (":cross-checked" if check else ""), model))
            e.evidence.append(Evidence(kind="formula_latex", value=latex[:300]))
            counts["formulas"] += 1
            if e.attributes.get("inline_formula"):
                counts["inline"] = counts.get("inline", 0) + 1
            elif params.attach_labels:
                n_cap += 1
                if self._attach_label(ir, e, items[k][1], self.prov("rule:formula-label"), n_cap) is not None:
                    counts["labels"] += 1
        counts.pop("vlm_model", None)
        ir.add_decision(stage="enrich", rule="formula.recognize", outcome="applied",
                        reason=f"detector={params.detector}, recognizer={params.recognizer}, cross_check={params.cross_check}",
                        features=counts)
        status = StageStatus.OK if not counts["disagree"] and not counts["vlm_errors"] else StageStatus.PARTIAL
        return StageResult(ir=ir, status=status, counts=counts, summary=", ".join(f"{k}={v}" for k, v in counts.items()))


def _trim(latex: str) -> str:
    """Sentence punctuation the crop picked up around the formula (": x^2 ... ,")."""
    return re.sub(r"^[\s:;,.]+|[\s:;,.]+$", "", latex or "")


def _merge_back(ir: DocumentIR, child: Element) -> None:
    """Undo a provisional inline-formula split: the spans go back into the paragraph."""
    parent = ir.elements[child.parent_id]
    parent.content = sorted(parent.content + child.content, key=lambda r: r.seq)
    parent.children.remove(child.id)
    ir.elements.pop(child.id, None)


def _drop_empty(ir: DocumentIR, e: Element) -> None:
    """Remove an element left without content and children, and containers that become empty because of it."""
    while e is not None and e.id != ir.root_id and not e.content and not e.children:
        parent = ir.elements.get(e.parent_id) if e.parent_id else None
        if parent is not None and e.id in parent.children:
            parent.children.remove(e.id)
        ir.elements.pop(e.id, None)
        e = parent
