"""Long descriptions for complex figures (D32): only facts on which two independent VLM readings agree.

A short alt text says what a figure is; a Gantt chart, a data chart or a flowchart also carries details (periods,
values, steps) that a blind reader cannot get from it. This step adds those details to the Figure's /Alt:

1. **Kind** (one VLM call on the figure crop): ``grid`` (table image, Gantt chart, timeline matrix), ``chart``
   (bar/line/pie values), ``flow`` (flowchart, process or relation diagram) or ``simple`` (photo, logo, icon,
   illustration the short alt covers). ``simple`` or low confidence: nothing changes.
2. **Two readings** of the facts with different framings, so that misreadings rarely coincide:
   * grid: the figure cut into 4 and into 6 horizontal strips, the header rows repeated on top of every strip (the
     VLM behind uniGPT sees each image at about 256 tokens; a whole Gantt chart is unreadable at that resolution);
   * chart, flow: the crop with a small and with a larger margin.
3. **Agreement:** a fact is kept only if both readings contain it (normalised text, numbers within 1 %). If the
   figure has a text layer, its labels must also occur in that text.
4. The description is composed by the code from the agreed facts (no free model text), in the document language,
   and appended to the existing alt text; facts that did not agree are left out and the text says so.

Measured before implementation (Abschlussbericht PerEpi p. 9, gemma-4-31B-it, one run each): whole image 0 of 23
periods correct; 4 strips 18 correct + 1 invented row; 6 strips 17 correct; agreement of the two strip readings 16
facts, all correct, none wrong (development-log 2026-11-13).
"""

from __future__ import annotations

import io
import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from typing import Optional

from pydantic import BaseModel, Field

from pdfa11y.adapters.ai import prompts as P
from pdfa11y.adapters.ai.base import AIBudgetExceeded, AIError, AIImage, AIRequest, AIUnavailable
from pdfa11y.adapters.enrich.langdetect import primary
from pdfa11y.ir.models import BBox, DocumentIR, Element, Evidence, Role, Severity
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

COMPLEX_HINTS = re.compile(r"diagram|chart|graph|gantt|timeline|flow|schema|schematic|infographic|table|matrix|plot|"
                           r"map|diagramm|grafik|tabelle|zeitplan|ablauf|übersicht|struktur|karte", re.I)
LABELS = {"de": ("Einzelheiten:", "Weitere Angaben waren nicht sicher ablesbar.", "von", "bis", "nach"),
          "en": ("Details:", "Further details could not be read reliably.", "from", "to", "to")}
CONNECTED = {"de": "ist verbunden mit", "en": "is connected to"}
FLOW_HEADS = {"de": ("Elemente:", "Verbindungen:"), "en": ("Elements:", "Connections:")}
FIELD_NAMES = {"de": {"start": "Beginn", "begin": "Beginn", "beginn": "Beginn", "end": "Ende", "ende": "Ende"},
               "en": {"start": "start", "begin": "start", "beginn": "start", "end": "end", "ende": "end"}}
DANGLING = re.compile(r"(?:\s+(?:und|oder|der|die|das|des|von|für|mit|and|or|of|the|for|with|to)|[\s,;:-]+)+$", re.I)


def tidy(text: str) -> str:
    """Box text cut by the model at a word limit: no trailing conjunction, article or punctuation."""
    return DANGLING.sub("", (text or "").strip())


class KindOut(BaseModel):
    kind: str = "simple"
    header_bottom: int = 0  # grid: y (0-1000 of the image height) where the header rows end
    confidence: float = Field(ge=0, le=1, default=0.5)


class GridField(BaseModel):
    name: str = ""
    value: str = ""


class GridRow(BaseModel):
    label: str = ""
    fields: list[GridField] = Field(default_factory=list)


class GridOut(BaseModel):
    rows: list[GridRow] = Field(default_factory=list)


class ChartFact(BaseModel):
    series: str = ""
    category: str = ""
    value: str = ""


class ChartOut(BaseModel):
    facts: list[ChartFact] = Field(default_factory=list)


class FlowEdge(BaseModel):
    source: str = ""
    target: str = ""
    label: str = ""
    directed: bool = True


class FlowNode(BaseModel):
    name: str = ""
    text: str = ""


class FlowOut(BaseModel):
    nodes: list[FlowNode] = Field(default_factory=list)
    edges: list[FlowEdge] = Field(default_factory=list)


class LongDescParams(AdapterParams):
    min_kind_confidence: float = 0.6
    min_facts: int = 3
    max_figures: int = 20
    min_page_share: float = 0.08  # figures without a complex hint are considered from this share of the page area
    strips: tuple[int, int] = (4, 6)
    render_px: int = 2400
    max_chars: int = 4000
    extend_author_alt: bool = True  # preserve: append the details to an author's alt text (the author text stays)


def figure_box(ir: DocumentIR, el: Element) -> Optional[BBox]:
    """The figure's bbox, or the union of its graphics and spans (figures adopted from existing tags have none)."""
    if el.bbox is not None:
        return el.bbox
    if not el.pages:
        return None
    page = ir.pages[el.pages[0]]
    graphics = {g.id: g for g in page.graphics}
    spans = {s.id: s for s in page.spans}
    boxes = [graphics[r.ref_id].bbox for r in el.content if r.kind == "graphic" and r.ref_id in graphics] + \
            [spans[r.ref_id].bbox for r in el.content if r.kind == "span" and r.ref_id in spans]
    return BBox.union_all(boxes) if boxes else None


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[\s ]+", " ", s).strip(" .;:,")
    return s.replace("–", "-").replace("—", "-")


def _num(s: str) -> Optional[float]:
    m = re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", norm(s).replace(" ", "").rstrip("%"))
    return float(m.group(0).replace(",", ".")) if m else None


def same(a: str, b: str) -> bool:
    na, nb = norm(a), norm(b)
    if na == nb:
        return True
    x, y = _num(a), _num(b)
    if x is not None and y is not None:
        return abs(x - y) <= 0.01 * max(abs(x), abs(y), 1e-9)
    return bool(na) and SequenceMatcher(None, na, nb).ratio() >= 0.92


def _png(img) -> bytes:
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def strips(crop_png: bytes, n: int, header_bottom: int) -> list[bytes]:
    """The figure cut into n horizontal strips, each with the header rows (0..header_bottom/1000) on top."""
    from PIL import Image
    im = Image.open(io.BytesIO(crop_png)).convert("RGB")
    w, h = im.size
    top = max(0, min(int(h * header_bottom / 1000), h // 3))
    head = im.crop((0, 0, w, top)) if top else None
    step = max(1, (h - top) // n)
    out = []
    for k in range(n):
        y0 = top + k * step - (8 if k else 0)
        y1 = h if k == n - 1 else min(h, top + (k + 1) * step + 8)
        part = im.crop((0, y0, w, y1))
        canvas = Image.new("RGB", (w, (head.height if head else 0) + part.height), "white")
        if head:
            canvas.paste(head, (0, 0))
        canvas.paste(part, (0, head.height if head else 0))
        out.append(_png(canvas))
    return out


# --- agreement ------------------------------------------------------------------------------------------------

def agree_grid(a: list[GridRow], b: list[GridRow]) -> tuple[list[tuple[str, list[GridField]]], int]:
    """Rows present in both readings with the fields whose values agree; also the number of facts dropped."""
    kept, dropped = [], 0
    for ra in a:
        rb = next((r for r in b if same(r.label, ra.label)), None)
        if rb is None:
            dropped += len(ra.fields) or 1
            continue
        fields = []
        for fa in ra.fields:
            if any(same(fa.value, fb.value) and (same(fa.name, fb.name) or not fa.name or not fb.name)
                   for fb in rb.fields):
                fields.append(fa)
            else:
                dropped += 1
        if fields:
            kept.append((ra.label, fields))
    return kept, dropped


def agree_chart(a: list[ChartFact], b: list[ChartFact]) -> tuple[list[ChartFact], int]:
    kept = [f for f in a if any(same(f.series, g.series) and same(f.category, g.category) and same(f.value, g.value)
                                for g in b)]
    return kept, len(a) - len(kept)


def agree_nodes(a: list[FlowNode], b: list[FlowNode]) -> tuple[list[FlowNode], int]:
    """Boxes whose name and full text agree in both readings (a box without arrows is described as well)."""
    kept = [n for n in a if any(same(n.name, m.name) and same(n.text, m.text) for m in b)]
    return kept, len(a) - len(kept)


def agree_flow(a: list[FlowEdge], b: list[FlowEdge]) -> tuple[list[FlowEdge], int]:
    kept = []
    for e in a:
        m = next((f for f in b if same(e.source, f.source) and same(e.target, f.target)), None)
        if m is not None:  # direction only if both readings saw an arrow
            kept.append(e.model_copy(update={"directed": e.directed and m.directed}))
    return kept, len(a) - len(kept)


# --- the stage ------------------------------------------------------------------------------------------------

class GenAILongDescription(StageAdapter):
    name = "genai_long_description"
    stage = Stage.ENRICH
    version = "1.0"
    description = "Details of complex figures (grid, chart, flow) from two agreeing VLM readings, appended to /Alt (D32)."
    requires = ("vlm",)
    uses_genai = True
    deterministic = False
    Params = LongDescParams

    def run(self, ir: Optional[DocumentIR], ctx, params: LongDescParams) -> StageResult:  # type: ignore[override]
        from pdfa11y.adapters.ai.render import crop_png, render_page_png
        from pdfa11y.adapters.ai.stage_adapters import _gateway, _prov, _usage
        assert ir is not None
        gw = _gateway(ctx)
        start = len(gw.ledger)
        counts: dict[str, int] = defaultdict(int)
        lang = primary(ir.metadata.lang) or "en"
        labels = LABELS.get(lang, LABELS["en"])
        figs = [e for e in self._candidates(ir, params)][: params.max_figures]
        counts["candidates"] = len(figs)
        renders: dict[int, bytes] = {}
        spans = ir.span_index()
        for el in figs:
            pg = el.pages[0]
            page = ir.pages[pg]
            if pg not in renders:
                renders[pg] = render_page_png(ctx.working_pdf, pg, max_px=params.render_px)[0]

            box = figure_box(ir, el)

            def crop(pad: float) -> bytes:
                b = box
                px, py = pad * b.width, pad * b.height
                nb = BBox(x0=max(0.0, (b.x0 - px) / page.width), x1=min(1.0, (b.x1 + px) / page.width),
                          y0=max(0.0, 1 - (b.y1 + py) / page.height), y1=min(1.0, 1 - (b.y0 - py) / page.height))
                return crop_png(renders[pg], nb)
            base = crop(0.02)
            context = f"Short alternative text: {el.alt}\nRequested language: {ir.metadata.lang or lang}"
            try:
                kind_out, resp = gw.call("vlm", self._req("longdesc_kind", P.LONGDESC_KIND_SYSTEM, P.LONGDESC_KIND_SCHEMA,
                                                          context, [base]), KindOut, stage="enrich")
                kind = (kind_out.kind or "simple").lower()
                if kind not in ("grid", "chart", "flow") or kind_out.confidence < params.min_kind_confidence:
                    counts["simple"] += 1
                    continue
                if kind == "grid":
                    reads = [self._grid(gw, context, strips(base, n, kind_out.header_bottom)) for n in params.strips]
                    facts, dropped = agree_grid(reads[0], reads[1])
                    n_facts = sum(len(f) for _, f in facts)
                elif kind == "chart":
                    reads = [self._one(gw, P.LONGDESC_CHART_SYSTEM, P.LONGDESC_CHART_SCHEMA, ChartOut, context, img).facts
                             for img in (base, crop(0.12))]
                    facts, dropped = agree_chart(reads[0], reads[1])
                    n_facts = len(facts)
                else:
                    reads = [self._one(gw, P.LONGDESC_FLOW_SYSTEM, P.LONGDESC_FLOW_SCHEMA, FlowOut, context, img)
                             for img in (base, crop(0.12))]
                    nodes, dn = agree_nodes(reads[0].nodes, reads[1].nodes)
                    edges, de = agree_flow(reads[0].edges, reads[1].edges)
                    facts, dropped = (nodes, edges), dn + de
                    n_facts = len(nodes) + len(edges)
            except AIUnavailable:
                raise
            except AIBudgetExceeded as exc:
                ir.add_issue("enrich.genai_budget_reached", f"{exc}; long descriptions stopped", Severity.WARNING,
                             stage="enrich", requirement_ids=["PER-02"])
                break
            except AIError as exc:
                counts["errors"] += 1
                ir.add_issue("enrich.long_description_failed", f"{el.id}: {exc}", Severity.WARNING, stage="enrich",
                             element_id=el.id, requirement_ids=["PER-02"])
                continue
            facts, ungrounded = self._grounded(ir, el, kind, facts, spans)
            dropped += ungrounded
            if n_facts - ungrounded < params.min_facts:
                counts["too_few_agreed"] += 1
                ir.add_decision(stage="enrich", rule="genai.long_description.skip", outcome="kept_alt",
                                reason=f"{kind}: {n_facts - ungrounded} agreed facts < {params.min_facts}",
                                features={"element": el.id, "dropped": dropped})
                continue
            text = self._compose(kind, facts, labels, dropped, lang)
            new_alt = f"{(el.alt or '').rstrip()} {labels[0]} {text}".strip()
            if len(new_alt) > params.max_chars:
                new_alt = new_alt[: params.max_chars].rsplit(". ", 1)[0] + ". " + labels[1]
            el.attributes["long_description"] = text
            el.attributes["long_description_kind"] = kind
            el.alt = new_alt
            el.needs_review = True
            el.provenance.append(_prov(self, "enrich", self._req("longdesc", "", {}, context, []), resp,
                                       f"{kind} details: {n_facts} agreed, {dropped} dropped"))
            el.evidence.append(Evidence(kind="long_description", detail=f"{kind}; agreed {n_facts}; dropped {dropped}"))
            ir.add_decision(stage="enrich", rule="genai.long_description.add", outcome=kind,
                            reason=f"{n_facts} facts agreed by two readings, {dropped} dropped",
                            features={"element": el.id, "page": pg})
            counts[f"added_{kind}"] += 1
        c = dict(counts)
        status = StageStatus.OK if not counts.get("errors") else StageStatus.PARTIAL
        return StageResult(ir=ir, status=status, counts=c, usage=_usage(gw, start),
                           summary=", ".join(f"{k}={v}" for k, v in sorted(c.items())))

    # ------------------------------------------------------------------------------------------------------------
    def _candidates(self, ir: DocumentIR, params: LongDescParams):
        for el in ir.elements.values():
            if el.role != Role.FIGURE or not el.alt or not el.pages or el.decorative:
                continue
            box = figure_box(ir, el)
            if box is None:
                continue
            if el.attributes.get("long_description"):
                continue
            if el.attributes.get("alt_source") not in ("genai", "caption", "vlm_page_structure") and \
                    not params.extend_author_alt:
                continue
            page = ir.pages[el.pages[0]]
            share = box.area / max(page.width * page.height, 1.0)
            cap = ir.elements.get(el.caption_id).text if el.caption_id and el.caption_id in ir.elements else ""
            hint = COMPLEX_HINTS.search(" ".join([el.attributes.get("figure_type") or "", el.alt or "", cap or ""]))
            if hint or share >= params.min_page_share:
                yield el

    @staticmethod
    def _req(purpose: str, system: str, schema: dict, context: str, images: list[bytes]) -> AIRequest:
        return AIRequest(purpose=purpose, system=system, schema=schema, user_text=P.fence(context),
                         images=[AIImage(i, label=f"Image {k + 1}:") for k, i in enumerate(images)],
                         max_tokens=4000, prompt_version=P.LONGDESC_VERSION)

    def _one(self, gw, system, schema, cls, context, img):
        out, _ = gw.call("vlm", self._req("longdesc_read", system, schema, context, [img]), cls, stage="enrich")
        return out

    def _grid(self, gw, context, imgs: list[bytes]) -> list[GridRow]:
        rows: list[GridRow] = []
        for k, img in enumerate(imgs):
            out = self._one(gw, P.LONGDESC_GRID_SYSTEM, P.LONGDESC_GRID_SCHEMA, GridOut,
                            context + f"\nStrip {k + 1} of {len(imgs)}.", img)
            for r in out.rows:
                if r.label and not any(same(r.label, x.label) for x in rows):  # overlapping strips repeat a row
                    rows.append(r)
        return rows

    @staticmethod
    def _grounded(ir: DocumentIR, el: Element, kind: str, facts, spans) -> tuple[list, int]:
        """With a text layer inside the figure, labels must occur in it (values read from bars are not checked)."""
        text = norm(" ".join(spans[r.ref_id].text for r in el.content if r.kind == "span" and r.ref_id in spans))
        page = ir.pages[el.pages[0]]
        box = figure_box(ir, el)
        if len(text) < 20 and box is not None:
            inside = [s.text for s in page.spans if box.contains_point(s.bbox.cx, s.bbox.cy, tol=1.0)]
            text = norm(" ".join(inside))
        if len(text) < 20:
            return facts, 0

        def ok(label: str) -> bool:
            words = [w for w in re.findall(r"\w+", norm(label)) if len(w) > 1]
            return not words or sum(1 for w in words if w in text) >= 0.8 * len(words)
        if kind == "grid":
            kept = [(lab, f) for lab, f in facts if ok(lab)]
        elif kind == "chart":
            kept = [f for f in facts if ok(f.series) and ok(f.category)]
        else:
            nodes, edges = facts
            kn = [n for n in nodes if ok(n.name)]
            ke = [e for e in edges if ok(e.source) and ok(e.target)]
            return (kn, ke), len(nodes) + len(edges) - len(kn) - len(ke)
        return kept, len(facts) - len(kept)

    @staticmethod
    def _compose(kind: str, facts, labels, dropped: int, lang: str = "en") -> str:
        names = FIELD_NAMES.get(lang, FIELD_NAMES["en"])
        parts = []
        if kind == "grid":
            for label, fields in facts:
                parts.append(f"{label.strip()}: " + "; ".join(
                    f"{names.get(norm(f.name), f.name.strip())} {f.value.strip()}".strip() for f in fields) + ".")
        elif kind == "chart":
            for f in facts:
                parts.append(", ".join(x for x in (f.series.strip(), f.category.strip()) if x) + f": {f.value.strip()}.")
        else:
            nodes, edges = facts
            heads = FLOW_HEADS.get(lang, FLOW_HEADS["en"])
            if nodes:
                def node(n) -> str:
                    name, text = n.name.strip(), " ".join(n.text.split())
                    if not text or same(text, name):
                        return name.rstrip(" .;")
                    if norm(text).startswith(norm(name)):  # the box text repeats its title
                        return text.rstrip(" .;")
                    return f"{name}: {text}".rstrip(" .;")
                parts.append(heads[0] + " " + "; ".join(node(n) for n in nodes) + ".")
            if edges:
                parts.append(heads[1])
            for e in edges:
                src, tgt = tidy(e.source), tidy(e.target)
                core = (f"{labels[2]} {src} {labels[4]} {tgt}" if e.directed else
                        f"{src} {CONNECTED.get(lang, CONNECTED['en'])} {tgt}")
                parts.append(core + (f" ({e.label.strip()})" if e.label.strip() else "") + ".")
        if dropped:
            parts.append(labels[1])
        return " ".join(parts)
