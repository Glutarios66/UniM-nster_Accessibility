"""Stage 3 - Deterministic document structure analysis.

Every decision is a transparent rule; the rule name is stored as evidence on
the element so that the evaluation can attribute errors to rules.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import median
from typing import Optional

from pdfa11y.ir.models import (
    ArtifactInfo, BBox, ContentRef, DocumentIR, Element, Evidence, GraphicKind, GraphicObject, Line,
    ListInfo, PageIR, Provenance, Role, Severity, TableCellInfo, TextSpan,
)
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

TOC_ENTRY_RE = re.compile(r"(?:\.\s?){3,}\s*[0-9ivxlcdm]{1,6}\s*$|…+\s*[0-9ivxlcdm]{1,6}\s*$", re.I)
TOC_MIN_ENTRIES = 3  # a single dotted line is no table of contents
# brochures (InDesign): "6 Grußworte", "11 Die Universität ..." - page number first, no leaders, each entry linked
TOC_LEAD_RE = re.compile(r"^\s*[0-9ivxlcdm]{1,4}\s+\S", re.I)
CAPTION_RE = re.compile(r"^\s*(figure|fig\.?|table|tab\.?|abbildung|abb\.|tabelle|chart|diagram|exhibit)\s*\d+[\.:]?", re.I)
BULLET_RE = re.compile(r"^\s*([•◦▪▫‣⁃●○■□∙·\-–—*]|\(cid:\d+\)|[\uf0b7\uf0a7\uf076\uf0d8])\s+")
ENUM_RE = re.compile(r"^\s*(\(?(\d{1,3}|[a-zA-Z]|[ivxlcdm]{1,6}|[IVXLCDM]{1,6})[\.\)])\s+")
NUMBERED_HEADING_RE = re.compile(r"^\s*((\d+)(\.\d+)*)\.?\s+\S")
PAGE_NUM_RE = re.compile(r"^\s*(page\s*)?[-–—]?\s*\d{1,4}\s*[-–—]?\s*(of\s*\d+)?\s*$|^\s*seite\s*\d+", re.I)
BARE_NUM_RE = re.compile(r"^\s*(\d{1,3})\s+\S")
SENT_END_RE = re.compile(r"[\.\!\?:;]\s*[\"”’)]?\s*$")
SUBHEADING_SIZE_RATIO = 0.9  # "clearly smaller" heading font for SUBHEADING_FIX (same size, only not bold: no)
FIGURE_MAX_LABEL_TEXT = 150  # characters of text a vector figure may absorb (PER-20)


class RuleStructureParams(AdapterParams):
    margin_ratio: float = 0.07  # header/footer band height as fraction of page height
    heading_size_ratio: float = 1.12
    max_heading_lines: int = 3
    max_heading_chars: int = 160
    min_figure_area_ratio: float = 0.004  # images smaller than this (and in margins) are decorative candidates
    detect_tables: bool = True
    sections: bool = True  # group content into Sect elements by heading hierarchy
    merge_continuations: bool = True  # merge paragraphs split across columns/pages
    vector_figure_min_paths: int = 4
    vector_figure_min_area: float = 2500.0
    # single complex vector paths (logos with outlined lettering) become *candidate* Figures that a VLM must confirm
    # (genai_alt_text); unconfirmed candidates go back to artifacts (pikepdf_writer). Off unless a VLM step follows.
    vector_logo_candidates: bool = False
    toc_linked_entries: bool = True  # TOC from lines that start with a page number and carry an internal link
    vector_logo_min_ops: int = 16  # path operators of the unit; a rule or border has 1-5


@dataclass
class Block:
    lines: list[Line]
    kind: str = "p"  # p|heading|list_item|caption|toc
    page: int = 0
    level: Optional[int] = None
    evidence: list[Evidence] = field(default_factory=list)
    marker: Optional[str] = None
    marker_x: float = 0.0
    continued_from: Optional["Block"] = None
    extra_lines: list[Line] = field(default_factory=list)  # continuation lines on other pages/columns

    @property
    def all_lines(self) -> list[Line]:
        return self.lines + self.extra_lines

    @property
    def text(self) -> str:
        return " ".join(l.text for l in self.all_lines)

    @property
    def size(self) -> float:
        return median(l.font_size for l in self.lines)

    @property
    def bold(self) -> float:
        return sum(l.bold_ratio for l in self.lines) / len(self.lines)

    @property
    def bbox(self) -> BBox:
        b = BBox.union_all([l.bbox for l in self.lines])
        assert b is not None
        return b


class RuleBasedStructure(StageAdapter):
    name = "rule_based"
    stage = Stage.STRUCTURE
    version = "1.0"
    description = "Deterministic rules: artifacts, tables (pdfplumber), figures, paragraphs, headings, lists, links."
    Params = RuleStructureParams

    def run(self, ir: Optional[DocumentIR], ctx, params: RuleStructureParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        analyzer = _Analyzer(ir, ctx, params, self)
        analyzer.analyze()
        counts = Counter(e.role.value for e in ir.elements.values())
        status = StageStatus.OK
        return StageResult(ir=ir, status=status,
                           summary=", ".join(f"{k}={v}" for k, v in sorted(counts.items())),
                           counts=dict(counts))


class _Analyzer:
    def __init__(self, ir: DocumentIR, ctx, params: RuleStructureParams, adapter: StageAdapter):
        self.ir = ir
        self.ctx = ctx
        self.p = params
        self.adapter = adapter
        self.spans = ir.span_index()
        self.n = 0
        self.seq = 0
        self.elements: dict[str, Element] = {}
        self.consumed_spans: set[str] = set()
        self.consumed_graphics: set[str] = set()
        self.body_size = self._body_size()

    # ---------------------------------------------------------------- utils
    def _id(self, prefix: str = "e") -> str:
        self.n += 1
        return f"{prefix}{self.n}"

    def prov(self, method: str, note: Optional[str] = None) -> Provenance:
        return Provenance(stage="structure", adapter=self.adapter.name, adapter_version=self.adapter.version,
                          method=method, note=note)

    def _body_size(self) -> float:
        c: Counter[float] = Counter()
        for p in self.ir.pages:
            for s in p.spans:
                c[round(s.font_size * 2) / 2] += len(s.text)
        return c.most_common(1)[0][0] if c else 10.0

    def new_el(self, role: Role, parent: Optional[Element], **kw) -> Element:
        el = Element(id=self._id(), role=role, parent_id=parent.id if parent else None,
                     source_adapter=self.adapter.name, **kw)
        self.elements[el.id] = el
        if parent is not None:
            parent.children.append(el.id)
        return el

    def attach_spans(self, el: Element, spans: list[TextSpan]) -> None:
        for s in spans:
            if s.id in self.consumed_spans:
                continue
            self.consumed_spans.add(s.id)
            el.content.append(ContentRef(kind="span", ref_id=s.id, page=s.page, seq=self.seq))
            self.seq += 1
            if s.page not in el.pages:
                el.pages.append(s.page)
        texts = [self.spans[r.ref_id] for r in el.content if r.kind == "span"]
        el.text = _join(texts)
        bb = BBox.union_all([t.bbox for t in texts if t.page == (el.pages[0] if el.pages else 0)])
        if bb is not None:
            el.bbox = bb

    def attach_graphic(self, el: Element, g: GraphicObject) -> None:
        if g.id in self.consumed_graphics:
            return
        self.consumed_graphics.add(g.id)
        el.content.append(ContentRef(kind="graphic", ref_id=g.id, page=g.page, seq=self.seq))
        self.seq += 1
        if g.page not in el.pages:
            el.pages.append(g.page)
        el.bbox = g.bbox if el.bbox is None else el.bbox.union(g.bbox)

    # ------------------------------------------------------------- analysis
    def analyze(self) -> None:
        ir = self.ir
        root = self.new_el(Role.DOCUMENT, None)
        self.root = root
        # Artifacts are children of the root in the IR (so the tree stays connected);
        # the writer never emits them as structure elements.
        self.artifact_root = root
        self.detect_artifacts()
        tables_by_page = self.detect_tables() if self.p.detect_tables else {}
        figures_by_page = self.detect_figures()
        blocks_by_page: dict[int, list[Block]] = {}
        for page in ir.pages:
            blocks_by_page[page.index] = self.segment(page)
        self.classify(blocks_by_page)
        if self.p.merge_continuations:
            self.merge_continuations(blocks_by_page)
        self.associate_captions(blocks_by_page, figures_by_page, tables_by_page)
        self.build_tree(blocks_by_page, figures_by_page, tables_by_page)
        self.attach_links()
        self.attach_remaining()
        ir.elements = self.elements
        ir.root_id = root.id
        self.assign_reading_order()

    # -- artifacts --------------------------------------------------------
    def detect_artifacts(self) -> None:
        ir = self.ir
        band: dict[str, list[tuple[int, Line]]] = defaultdict(list)
        for page in ir.pages:
            h = page.height
            for ln in page.lines:
                top = ln.bbox.y0 > h * (1 - self.p.margin_ratio)
                bottom = ln.bbox.y1 < h * self.p.margin_ratio
                if not (top or bottom):
                    continue
                key = ("T" if top else "B") + re.sub(r"\d+", "#", ln.text.strip().lower())
                band[key].append((page.index, ln))
        n_pages = len(ir.pages)
        for key, items in band.items():
            pages = {pi for pi, _ in items}
            for pi, ln in items:
                is_pnum = bool(PAGE_NUM_RE.match(ln.text))
                repeated = len(pages) >= 2 or n_pages == 1 and False
                if not (is_pnum or repeated):
                    continue
                sub = "Header" if key.startswith("T") else "Footer"
                reason = ("page-number pattern" if is_pnum else f"repeated on {len(pages)} pages") + f" in {sub.lower()} band"
                el = self.new_el(Role.ARTIFACT, self.artifact_root, artifact=ArtifactInfo(
                    type="Pagination", subtype=sub if not is_pnum else "Footer" if sub == "Footer" else "Header", reason=reason),
                    confidence=0.9 if repeated else 0.75,
                    evidence=[Evidence(kind="margin_band", value=sub, detail=reason)],
                    provenance=[self.prov("rule:artifact-margin-band")])
                self.attach_spans(el, [self.spans[s] for s in ln.span_ids])
        # text that the author marked as /Artifact *inside a form XObject* (InDesign/Acrobat running headers and
        # footers). A form Do is one unsplittable unit, so tagging it would nest an Artifact inside tagged content
        # (PDF/UA-1 7.1-1/-2); honour the author's decision when every span of that Do carries the mark.
        for page in ir.pages:
            by_op: dict[int, list[TextSpan]] = defaultdict(list)
            for s in page.spans:
                if s.in_form_xobject:
                    by_op[s.op_index].append(s)
            for op, ss in sorted(by_op.items()):
                if not all(s.source_artifact for s in ss) or all(s.id in self.consumed_spans for s in ss):
                    continue
                h = page.height
                b = BBox.union_all([s.bbox for s in ss])
                margin = b is not None and (b.y0 > h * (1 - self.p.margin_ratio * 1.3) or b.y1 < h * self.p.margin_ratio * 1.3)
                el = self.new_el(Role.ARTIFACT, self.artifact_root, artifact=ArtifactInfo(
                    type="Pagination" if margin else "Layout",
                    subtype=("Header" if b.y0 > h / 2 else "Footer") if margin and b is not None else None,
                    reason="marked as artifact by the author inside a form XObject"),
                    confidence=0.9, evidence=[Evidence(kind="source_artifact_mark", value="form",
                                                       detail=f"op {op}: {len(ss)} spans")],
                    provenance=[self.prov("rule:source-artifact-in-form")])
                self.attach_spans(el, ss)
        # graphics in margin bands, repeated images, background shadings
        digests: dict[str, set[int]] = defaultdict(set)
        for page in ir.pages:
            for g in page.graphics:
                if g.image_digest:
                    digests[g.image_digest].add(page.index)
        for page in ir.pages:
            h, w = page.height, page.width
            for g in page.graphics:
                reason = None
                in_margin = g.bbox.y0 > h * (1 - self.p.margin_ratio * 1.3) or g.bbox.y1 < h * self.p.margin_ratio * 1.3
                if g.kind == GraphicKind.SHADING:
                    reason = "shading fill (background)"
                elif g.kind in (GraphicKind.IMAGE, GraphicKind.INLINE_IMAGE):
                    if g.image_digest and len(digests[g.image_digest]) >= 2 and in_margin:
                        reason = f"same image repeated on {len(digests[g.image_digest])} pages in margin"
                    elif in_margin and g.bbox.area < self.p.min_figure_area_ratio * w * h:
                        reason = "small image in page margin"
                    elif page.features.is_scanned and g.bbox.area > 0.5 * w * h and page.features.invisible_text_chars:
                        reason = "page scan image underneath OCR text layer"
                elif g.kind == GraphicKind.PATH and in_margin:
                    reason = "vector graphic in header/footer band"
                elif g.kind == GraphicKind.PATH and g.bbox.area > 0.85 * w * h:
                    reason = "page-sized background path"
                if reason:
                    el = self.new_el(Role.ARTIFACT, self.artifact_root,
                                     artifact=ArtifactInfo(type="Pagination" if in_margin and "margin" in reason else "Layout"
                                                           if "background" not in reason else "Background",
                                                           subtype="Header" if g.bbox.y0 > h / 2 and in_margin else
                                                           ("Footer" if in_margin else None), reason=reason),
                                     decorative=True, confidence=0.8,
                                     evidence=[Evidence(kind="decorative_rule", detail=reason)],
                                     provenance=[self.prov("rule:decorative-graphic")])
                    self.attach_graphic(el, g)

    # -- tables -----------------------------------------------------------
    def detect_tables(self) -> dict[int, list[dict]]:
        out: dict[int, list[dict]] = defaultdict(list)
        try:
            import pdfplumber
        except ImportError:  # pragma: no cover
            self.ir.add_issue("structure.tables_unavailable", "pdfplumber not installed", Severity.WARNING,
                              stage="structure", requirement_ids=["PER-13"])
            return out
        candidates = [p for p in self.ir.pages if sum(1 for g in p.graphics if g.is_line or g.is_rect) >= 4]
        if not candidates:
            return out
        with pdfplumber.open(str(self.ctx.working_pdf)) as pdf:
            for page in candidates:
                pp = pdf.pages[page.index]
                if page.rotation:
                    self.ir.add_issue("structure.table_rotated_page", "table detection skipped on rotated page",
                                      Severity.INFO, stage="structure", page=page.index, requirement_ids=["PER-13"])
                    continue
                try:
                    tables = pp.find_tables({"vertical_strategy": "lines", "horizontal_strategy": "lines"})
                except Exception as exc:
                    self.ir.add_issue("structure.table_error", f"table detection failed: {exc}", Severity.WARNING,
                                      stage="structure", page=page.index)
                    continue
                H = float(pp.height)
                for t in tables:
                    cells = [c for c in t.cells if c]
                    if len(cells) < 4:
                        continue
                    boxes = [BBox(x0=c[0], y0=H - c[3], x1=c[2], y1=H - c[1]) for c in cells]
                    xs = sorted({round(b.x0, 1) for b in boxes} | {round(b.x1, 1) for b in boxes})
                    ys = sorted({round(b.y1, 1) for b in boxes} | {round(b.y0, 1) for b in boxes}, reverse=True)
                    xs = _dedupe(xs); ys = _dedupe(ys, reverse=True)
                    ncols, nrows = len(xs) - 1, len(ys) - 1
                    if ncols < 2 or nrows < 2:
                        continue
                    grid = []
                    for b in boxes:
                        c0 = _nearest(xs, b.x0); c1 = _nearest(xs, b.x1)
                        r0 = _nearest(ys, b.y1); r1 = _nearest(ys, b.y0)
                        grid.append({"bbox": b, "row": r0, "col": c0, "rs": max(1, r1 - r0), "cs": max(1, c1 - c0), "spans": []})
                    tb = BBox(x0=t.bbox[0], y0=H - t.bbox[3], x1=t.bbox[2], y1=H - t.bbox[1])
                    for s in page.spans:
                        if s.id in self.consumed_spans or not tb.contains_point(s.bbox.cx, s.bbox.cy):
                            continue
                        for c in grid:
                            if c["bbox"].contains_point(s.bbox.cx, s.bbox.cy, tol=0.5):
                                c["spans"].append(s)
                                break
                    filled = sum(1 for c in grid if c["spans"])
                    if filled < 2:
                        continue
                    for c in grid:
                        for s in c["spans"]:
                            self.consumed_spans.add(s.id)
                    # the outer borders lie on (half outside) the table edge: compare with a slightly grown table box
                    tbg = _grow(tb, 3)
                    rule_graphics = [g for g in page.graphics if g.id not in self.consumed_graphics and g.kind == GraphicKind.PATH
                                     and tbg.intersection_area(_grow(g.bbox, 1)) >= 0.8 * max(_grow(g.bbox, 1).area, 1e-6)]
                    out[page.index].append({"bbox": tb, "grid": grid, "nrows": nrows, "ncols": ncols,
                                            "rules": rule_graphics, "caption": None})
                    for g in rule_graphics:
                        self.consumed_graphics.add(g.id)
        return out

    # -- figures ----------------------------------------------------------
    def detect_figures(self) -> dict[int, list[dict]]:
        out: dict[int, list[dict]] = defaultdict(list)
        for page in self.ir.pages:
            if page.features.is_scanned and page.features.invisible_text_chars == 0:
                continue  # scanned page without OCR: the scan is not a "figure"
            area = page.width * page.height
            for g in page.graphics:
                if g.id in self.consumed_graphics:
                    continue
                if g.kind in (GraphicKind.IMAGE, GraphicKind.INLINE_IMAGE) or (g.kind == GraphicKind.FORM and g.image_width):
                    rule = "rule:image-figure"
                    conf = 0.85 if g.bbox.area >= self.p.min_figure_area_ratio * area else 0.55
                    out[page.index].append({"bbox": g.bbox, "graphics": [g], "spans": [], "rule": rule, "conf": conf,
                                            "caption": None})
                    self.consumed_graphics.add(g.id)
            # vector clusters
            paths = [g for g in page.graphics if g.id not in self.consumed_graphics and g.kind in (GraphicKind.PATH, GraphicKind.FORM)]
            clusters = _cluster(paths, gap=6.0)
            line_of = {sid: ln for ln in page.lines for sid in ln.span_ids}
            for cl in clusters:
                bb = BBox.union_all([g.bbox for g in cl])
                assert bb is not None
                if len(cl) >= self.p.vector_figure_min_paths and bb.area >= self.p.vector_figure_min_area and \
                        not all(g.is_line for g in cl):
                    inside = [s for s in page.spans if s.id not in self.consumed_spans and bb.contains_point(s.bbox.cx, s.bbox.cy)]
                    # a text line that runs out of the cluster is body text crossing a background shape or frame
                    crossing = [s for s in inside if s.id in line_of and not _inside(line_of[s.id].bbox, bb, tol=2.0)]
                    sentences = {line_of[s.id].id for s in inside if s.id in line_of and s not in crossing
                                 and len(line_of[s.id].text.split()) >= 4}
                    # do not swallow body text: boxed paragraphs, info boxes, text on decorative shapes
                    # (figure labels are short; PER-20: text inside a Figure cannot reflow)
                    if sum(len(s.text) for s in inside) > 400 or len(sentences) >= 2 or \
                            (crossing and len(crossing) >= 0.3 * len(inside)):
                        continue
                    # infographics (numbers, labels, short phrases): more than label-length text stays outside the
                    # Figure as real text so it can reflow (pdfeval PER-20 flags > 200 characters in a Figure;
                    # 150 leaves room for differences in how spaces are counted)
                    if len(" ".join(s.text.strip() for s in inside)) > FIGURE_MAX_LABEL_TEXT:
                        inside = []
                    out[page.index].append({"bbox": bb, "graphics": cl, "spans": inside, "rule": "rule:vector-cluster-figure",
                                            "conf": 0.6, "caption": None})
                    for g in cl:
                        self.consumed_graphics.add(g.id)
                    for s in inside:
                        self.consumed_spans.add(s.id)
                elif self.p.vector_logo_candidates and bb.area >= self.p.vector_figure_min_area and \
                        bb.area < 0.6 * area and not all(g.is_line for g in cl) and \
                        max(g.op_end - g.op_start for g in cl) >= self.p.vector_logo_min_ops:
                    inside = [s for s in page.spans if s.id not in self.consumed_spans and bb.contains_point(s.bbox.cx, s.bbox.cy)]
                    if len(" ".join(s.text.strip() for s in inside)) > FIGURE_MAX_LABEL_TEXT:
                        continue  # text on a shape, not a logo
                    if any(g.kind in (GraphicKind.IMAGE, GraphicKind.INLINE_IMAGE) and
                           g.bbox.intersection_area(bb) >= 0.1 * bb.area for g in page.graphics):
                        # a shape behind or around photos (lehrreich p. 27): the VLM crop would show the photos
                        # and describe them, not the shape
                        continue
                    # the candidate takes no text: if it goes back to an artifact, its text must stay tagged as before
                    out[page.index].append({"bbox": bb, "graphics": cl, "spans": [], "rule": "rule:vector-logo-candidate",
                                            "conf": 0.4, "caption": None, "candidate": True})
                    for g in cl:  # only the graphics are reserved; the text stays free for its own P
                        self.consumed_graphics.add(g.id)
        return out

    # -- paragraph segmentation ------------------------------------------
    LIST_FIXES = True  # 2026-11-16: wrapped "200. Mal." lines continue the paragraph; isolated enumerations are text
    SUBHEADING_FIX = True  # 2026-11-18: in a run of headings larger than the first one, a smaller such heading is H2

    def _wrapped_marker_line(self, cur: list[Line], ln: Line) -> bool:
        """A line that starts like a list item but continues a wrapped paragraph ("... jährt sich in diesem Jahr zum" /
        "200. Mal. Am 18. November ..."): the block so far is a paragraph (its first line has no marker), its last line
        is full and does not end a sentence, and the new line starts at the paragraph's left edge."""
        if not cur or _marker(cur[0].text) is not None:
            return False  # inside a list a marker always starts the next item
        prev = cur[-1]
        if SENT_END_RE.search(prev.text) or len(prev.text.strip()) < 25:
            return False
        x1 = max(l.bbox.x1 for l in [*cur, ln])
        x0 = min(l.bbox.x0 for l in cur)
        width = x1 - x0
        full = prev.bbox.x1 >= x1 - 0.12 * width
        return full and abs(ln.bbox.x0 - x0) <= 3.0

    @staticmethod
    def _marker_class(m: str) -> str:
        m = m.strip("().")
        if m in ("-", "–", "—", "*"):
            return "dash"
        if m.isdigit():
            return "num"
        if len(m) == 1 and m.isalpha():
            return "alpha"
        if re.fullmatch(r"[ivxlcdm]+|[IVXLCDM]+", m):
            return "roman"
        return "bullet"

    @staticmethod
    def _marker_value(m: str, cls: str) -> Optional[int]:
        m = m.strip("().")
        if cls == "num" and m.isdigit():
            return int(m)
        if cls == "alpha" and len(m) == 1:
            return ord(m.lower())
        return None

    def _isolated_enumerations(self, blocks_by_page: dict[int, list[Block]]) -> None:
        """A list item marked with a number, letter, roman numeral, dash or asterisk needs a second item of the same
        kind at the same indent on its page, or the previous/next number or letter on its page or a neighbouring page
        (a list continued on the next page, GPT.pdf p. 3 "4."); otherwise it is text ("23. Juni 2026", "K. A.
        Musäus ...", "* gilt nicht ..."). Bullet glyphs (•, ●, ▪ ...) keep single-item lists."""
        items = [(pi, b) for pi in sorted(blocks_by_page) for b in blocks_by_page[pi] if b.kind == "list_item" and b.marker]
        for pi, b in items:
            cls = self._marker_class(b.marker)
            if cls == "bullet":
                continue
            mine = self._marker_value(b.marker, cls)
            if any(o is not b and self._marker_class(o.marker) == cls and
                   ((opi == pi and abs(o.marker_x - b.marker_x) <= 6) or
                    (abs(opi - pi) <= 1 and mine is not None and self._marker_value(o.marker, cls) in (mine - 1, mine + 1)))
                   for opi, o in items):
                continue  # same indent on the page, or the next/previous number (a list continued on the next page)
            b.kind = "p"
            b.evidence.append(Evidence(kind="isolated_enumeration", value=b.marker,
                                       detail="no second item of the same kind nearby: treated as text"))

    def _max_line_gap(self, prev: Line, ln: Line) -> float:
        """Largest gap (in units of the font size) that still continues the block.

        Body text: 0.45. Display lines (both bold, or both at least 1.25 x body size) of the same size are usually set
        with more leading; a multi-line title such as "Geschäftsordnung der Findungskommission / der Universität
        Münster / vom 10. April 2025" (gap 0.92) or a 20 pt cover title (gap 0.65) must stay one block (2026-11-16).
        A line that starts a numbered heading ("§ 2 ...", "2. ...") or that is a label ending with ":" (an info box
        "14 Professuren" / "Besonderheit:", lehrreich p. 5) never continues the previous one."""
        same_size = abs(prev.font_size - ln.font_size) <= 0.1 * max(prev.font_size, ln.font_size)
        display = (prev.bold_ratio >= 0.9 and ln.bold_ratio >= 0.9) or \
            min(prev.font_size, ln.font_size) >= 1.25 * self.body_size
        if same_size and display and not NUMBERED_HEADING_RE.match(ln.text) and not ln.text.lstrip().startswith("§") \
                and not ln.text.rstrip().endswith(":"):
            return 1.0
        return 0.45

    def segment(self, page: PageIR) -> list[Block]:
        lines = [l for l in page.lines if not all(s in self.consumed_spans for s in l.span_ids)]
        # drop spans already consumed (tables/figures/artifacts) from partially consumed lines
        clean: list[Line] = []
        for l in lines:
            ids = [s for s in l.span_ids if s not in self.consumed_spans]
            if len(ids) != len(l.span_ids):
                sp = [self.spans[s] for s in ids]
                l = l.model_copy(update={"span_ids": ids, "text": _join(sp), "bbox": BBox.union_all([s.bbox for s in sp])})
            clean.append(l)
        gaps = [clean[i].bbox.y0 - clean[i + 1].bbox.y1 for i in range(len(clean) - 1)
                if _x_overlap(clean[i].bbox, clean[i + 1].bbox) > 0 and clean[i].bbox.y0 > clean[i + 1].bbox.y1]
        typical_gap = median(gaps) if gaps else 3.0
        blocks: list[Block] = []
        cur: list[Line] = []
        for ln in clean:
            if cur:
                prev = cur[-1]
                gap = prev.bbox.y0 - ln.bbox.y1
                new = False
                if _x_overlap(prev.bbox, ln.bbox) <= 0 or gap < -0.5 * ln.font_size:
                    new = True  # column change or upward jump
                elif gap > max(typical_gap * 1.6 + 0.5, self._max_line_gap(prev, ln) * ln.font_size) and gap > typical_gap + 1.5:
                    new = True
                elif abs(prev.font_size - ln.font_size) > 0.1 * max(prev.font_size, ln.font_size):
                    new = True
                elif (prev.bold_ratio >= 0.9) != (ln.bold_ratio >= 0.9):
                    new = True
                elif _marker(ln.text) is not None and not (self.LIST_FIXES and self._wrapped_marker_line(cur, ln)):
                    new = True
                if new:
                    blocks.append(Block(lines=cur, page=page.index))
                    cur = []
            cur.append(ln)
        if cur:
            blocks.append(Block(lines=cur, page=page.index))
        return blocks

    # -- classification ---------------------------------------------------
    def _linked_toc_lines(self, pi: int, blocks: list[Block]) -> set[int]:
        """ids of lines that start with a page number and carry an internal link (no URI) of the source."""
        links = [a.rect for a in self.ir.pages[pi].annotations if a.subtype == "Link" and not a.uri and a.dest]
        if not links or not self.p.toc_linked_entries:
            return set()
        out = set()
        for b in blocks:
            for l in b.lines:
                if TOC_LEAD_RE.match(l.text) and len(l.text) <= 160 and \
                        any(l.bbox.intersection_area(r) >= 0.5 * max(l.bbox.area, 1e-6) for r in links):
                    out.add(id(l))
        return out if len(out) >= TOC_MIN_ENTRIES else set()

    def classify(self, blocks_by_page: dict[int, list[Block]]) -> None:
        body = self.body_size
        heading_blocks: list[Block] = []
        toc_entries = sum(1 for bs in blocks_by_page.values() for b in bs for l in b.lines if TOC_ENTRY_RE.search(l.text))
        for pi, blocks in blocks_by_page.items():
            linked = self._linked_toc_lines(pi, blocks)
            for b in blocks:
                text = b.text.strip()
                if toc_entries >= TOC_MIN_ENTRIES and TOC_ENTRY_RE.search(b.lines[0].text) \
                        and sum(1 for l in b.lines if TOC_ENTRY_RE.search(l.text)) * 2 >= len(b.lines):
                    b.kind = "toc"
                    b.evidence.append(Evidence(kind="toc_dot_leader", value=len(b.lines)))
                    continue
                n_linked = sum(1 for l in b.lines if id(l) in linked)
                if linked and id(b.lines[0]) in linked and n_linked * 2 > len(b.lines):
                    b.kind = "toc"
                    b.evidence.append(Evidence(kind="toc_linked_entries", value=n_linked,
                                               detail="lines start with a page number and carry an internal link"))
                    continue
                if CAPTION_RE.match(text) and len(text) < 400:
                    b.kind = "caption"
                    b.evidence.append(Evidence(kind="caption_regex", value=text[:30]))
                    continue
                m = _marker(b.lines[0].text)
                ratio = b.size / body if body else 1.0
                short = len(b.lines) <= self.p.max_heading_lines and len(text) <= self.p.max_heading_chars and \
                    sum(ch.isalpha() for ch in text) >= 2
                is_heading = short and (ratio >= self.p.heading_size_ratio or
                                        (b.bold >= 0.9 and ratio >= 0.95 and not SENT_END_RE.search(text)))
                if is_heading and m is not None and not NUMBERED_HEADING_RE.match(text):
                    is_heading = ratio >= self.p.heading_size_ratio
                if is_heading:
                    b.kind = "heading"
                    b.evidence.append(Evidence(kind="font_size_ratio", value=round(ratio, 2)))
                    b.evidence.append(Evidence(kind="bold_ratio", value=round(b.bold, 2)))
                    heading_blocks.append(b)
                elif m is not None:
                    b.kind = "list_item"
                    b.marker = m
                    b.marker_x = b.lines[0].bbox.x0
                    b.evidence.append(Evidence(kind="list_marker", value=m))
        if self.LIST_FIXES:
            self._isolated_enumerations(blocks_by_page)
        self._bare_number_lists(blocks_by_page)
        # heading levels: rank by (size, bold) with numbering depth as tie-breaker
        if heading_blocks:
            keys = sorted({(round(b.size * 2) / 2, round(b.bold)) for b in heading_blocks}, reverse=True)
            rank = {k: i + 1 for i, k in enumerate(keys)}
            for b in heading_blocks:
                lvl = rank[(round(b.size * 2) / 2, round(b.bold))]
                m = NUMBERED_HEADING_RE.match(b.text)
                if m:
                    depth = m.group(1).count(".") + 1
                    b.evidence.append(Evidence(kind="numbering_depth", value=depth))
                    # same visual style but deeper numbering => one level deeper
                    same_style = [x for x in heading_blocks if rank[(round(x.size * 2) / 2, round(x.bold))] == lvl]
                    depths = {NUMBERED_HEADING_RE.match(x.text).group(1).count(".") + 1
                              for x in same_style if NUMBERED_HEADING_RE.match(x.text)}
                    if len(depths) > 1:
                        lvl = lvl + (depth - min(depths))
                b.level = lvl
            # normalise: first heading becomes H1, no skipped levels
            seq = [b for pi in sorted(blocks_by_page) for b in blocks_by_page[pi]]
            pos = {id(b): i for i, b in enumerate(seq)}
            ordered = [b for b in seq if b.kind == "heading"]
            prev, prev_b = 0, None
            shift = ordered[0].level - 1 if ordered else 0
            anchor = None  # (rank, size) of the last heading whose style is larger than the first heading's
            for b in ordered:
                if prev_b is None or pos[id(b)] != pos[id(prev_b)] + 1:
                    anchor = None  # text in between: no longer the same group of headings
                lvl = b.level - shift
                if lvl < 1:
                    # styles larger than the first heading's all become H1; in a group of consecutive headings, one in
                    # a clearly smaller of these styles is a subheading of the larger one (GPT.pdf p. 13: "SCANNED
                    # DOCUMENT PAGE" 3.3x, then "Research note ..." 2.3x body size)
                    lvl = 1
                    if self.SUBHEADING_FIX and anchor is not None and b.level > anchor[0] \
                            and b.size <= SUBHEADING_SIZE_RATIO * anchor[1]:
                        b.evidence.append(Evidence(kind="subheading_of_larger_heading", value={"from": 1, "to": 2}))
                        lvl = 2
                    else:
                        anchor = (b.level, b.size)
                else:
                    anchor = None
                if lvl > prev + 1:
                    b.evidence.append(Evidence(kind="level_clamped", value={"from": lvl, "to": prev + 1}))
                    lvl = prev + 1
                b.level = min(lvl, 6)
                prev, prev_b = b.level, b

    def _bare_number_lists(self, blocks_by_page: dict[int, list[Block]]) -> None:
        """Blocks starting with bare integers 1, 2, 3 ... at the same indent form an ordered list."""
        seq = [b for pi in sorted(blocks_by_page) for b in blocks_by_page[pi]]
        i = 0
        while i < len(seq):
            run = []
            j = i
            expect = None
            while j < len(seq):
                b = seq[j]
                m = BARE_NUM_RE.match(b.lines[0].text)
                if b.kind != "p" or not m:
                    break
                n = int(m.group(1))
                if expect is None and n not in (0, 1):
                    break
                if expect is not None and (n != expect or abs(b.lines[0].bbox.x0 - run[0].lines[0].bbox.x0) > 2):
                    break
                run.append(b)
                expect = n + 1
                j += 1
            if len(run) >= 2:
                for b in run:
                    b.kind = "list_item"
                    b.marker = BARE_NUM_RE.match(b.lines[0].text).group(1)
                    b.marker_x = b.lines[0].bbox.x0
                    b.evidence.append(Evidence(kind="bare_number_sequence", value=b.marker))
                i = j
            else:
                i += 1

    def merge_continuations(self, blocks_by_page: dict[int, list[Block]]) -> None:
        seq: list[Block] = [b for pi in sorted(blocks_by_page) for b in blocks_by_page[pi]]
        merged: set[int] = set()
        for i in range(len(seq) - 1):
            a, b = seq[i], seq[i + 1]
            if a.kind != "p" or b.kind != "p" or id(a) in merged:
                continue
            last, first = a.all_lines[-1], b.lines[0]
            column_jump = _x_overlap(last.bbox, first.bbox) <= 0 or b.page != a.page or first.bbox.y1 > last.bbox.y0 + 5
            if not column_jump:
                continue
            if SENT_END_RE.search(last.text) or not first.text[:1].islower():
                continue
            if abs(a.size - b.size) > 0.5:
                continue
            a.extra_lines.extend(b.all_lines)
            a.evidence.append(Evidence(kind="continuation_merge", value=b.lines[0].id,
                                       detail="lowercase start after unterminated line in next column/page"))
            b.kind = "merged"
            merged.add(id(b))
            seq[i + 1] = a  # allow chained merges

    def associate_captions(self, blocks_by_page, figures_by_page, tables_by_page) -> None:
        """Pairs captions with figures/tables per page, nearest pair first.

        All caption-object pairs within the distance limit are assigned in order of increasing distance (ties in
        reading order), each caption and each object at most once. Before 2026-11-16 the captions were taken in
        reading order and each took its nearest *free* object, so a caption-like line above a chart could take the
        chart and leave the real caption below it to the next object, e.g. a decorative dot strip (GPT.pdf p. 5)."""
        for pi, blocks in blocks_by_page.items():
            pairs = []
            for order, b in enumerate(blocks):
                if b.kind != "caption":
                    continue
                is_table_cap = b.text.strip().lower().startswith(("table", "tab", "tabelle"))
                cands = (tables_by_page.get(pi, []) if is_table_cap else figures_by_page.get(pi, []))
                for oi, obj in enumerate(cands):
                    if obj["caption"] is not None or obj.get("candidate"):
                        continue  # a candidate may become an artifact again: never give it a caption
                    ob = obj["bbox"]
                    if _x_overlap(ob, b.bbox) <= 0:
                        continue
                    d = min(abs(ob.y0 - b.bbox.y1), abs(b.bbox.y0 - ob.y1))
                    if d <= 4 * self.body_size:
                        pairs.append((d, order, oi, b, obj))
            used_caps: set[int] = set()
            for d, _, _, b, obj in sorted(pairs, key=lambda p: (p[0], p[1], p[2])):
                if id(b) in used_caps or obj["caption"] is not None:
                    continue
                obj["caption"] = b
                used_caps.add(id(b))
                b.evidence.append(Evidence(kind="caption_distance", value=round(d, 1)))

    # -- tree building ----------------------------------------------------
    def build_tree(self, blocks_by_page, figures_by_page, tables_by_page) -> None:
        # Merge blocks, figures and tables into one reading-ordered stream per page.
        stream: list[tuple[str, object]] = []
        for page in self.ir.pages:
            pi = page.index
            items: list[tuple[float, str, object]] = []
            order_of_line = {l.id: i for i, l in enumerate(page.lines)}
            for b in blocks_by_page.get(pi, []):
                if b.kind == "merged":
                    continue
                items.append((order_of_line.get(b.lines[0].id, 0), "block", b))
            for kind, objs in (("figure", figures_by_page.get(pi, [])), ("table", tables_by_page.get(pi, []))):
                for o in objs:
                    items.append((self._insert_pos(page, o["bbox"], order_of_line), kind, o))
            items.sort(key=lambda t: (t[0], 0 if t[1] != "block" else 1))
            stream.extend((k, o) for _, k, o in items)

        section_stack: list[tuple[int, Element]] = []
        current_list: list[tuple[float, Element]] = []  # stack of (marker_x, L element)
        captions_used: set[int] = set()
        # captions associated with a figure/table are emitted together with that object, not as blocks
        associated = {id(o["caption"]) for objs in (*figures_by_page.values(), *tables_by_page.values())
                      for o in objs if o.get("caption") is not None}

        def container() -> Element:
            return section_stack[-1][1] if (self.p.sections and section_stack) else self.root

        current_toc: Optional[Element] = None
        for kind, obj in stream:
            if kind == "block":
                b: Block = obj  # type: ignore[assignment]
                if b.kind == "caption" and (id(b) in captions_used or id(b) in associated):
                    continue
                if b.kind != "list_item":
                    current_list = []
                if b.kind != "toc":
                    current_toc = None
                if b.kind == "heading":
                    lvl = b.level or 1
                    if self.p.sections:
                        while section_stack and section_stack[-1][0] >= lvl:
                            section_stack.pop()
                        sect = self.new_el(Role.SECT, container(), provenance=[self.prov("rule:section-by-heading")])
                        section_stack.append((lvl, sect))
                    el = self.new_el(Role.heading(lvl), container(), heading_level=lvl, confidence=0.8,
                                     evidence=b.evidence, provenance=[self.prov("rule:heading-font-cluster")])
                    self.attach_spans(el, self._block_spans(b))
                elif b.kind == "list_item":
                    self._list_item(b, container, current_list)
                elif b.kind == "toc":
                    if current_toc is None:
                        current_toc = self.new_el(Role.TOC, container(), confidence=0.8, evidence=b.evidence,
                                                  provenance=[self.prov("rule:toc-dot-leaders")])
                    item: list[Line] = []
                    lead = any(ev.kind == "toc_linked_entries" for ev in b.evidence)
                    for line in b.all_lines:  # one TOCI per entry; a wrapped title belongs to the entry it ends in
                        if lead and item and TOC_LEAD_RE.match(line.text):
                            # page number first: a numbered line starts the next entry
                            toci = self.new_el(Role.TOCI, current_toc, confidence=0.8,
                                               provenance=[self.prov("rule:toc-linked-entries")])
                            self.attach_spans(toci, [self.spans[s] for ln in item for s in ln.span_ids])
                            item = []
                        item.append(line)
                        if not lead and TOC_ENTRY_RE.search(line.text):
                            toci = self.new_el(Role.TOCI, current_toc, confidence=0.8,
                                               provenance=[self.prov("rule:toc-dot-leaders")])
                            self.attach_spans(toci, [self.spans[s] for ln in item for s in ln.span_ids])
                            item = []
                    if item:
                        toci = self.new_el(Role.TOCI, current_toc, confidence=0.6, provenance=[self.prov("rule:toc-dot-leaders")])
                        self.attach_spans(toci, [self.spans[s] for ln in item for s in ln.span_ids])
                elif b.kind == "caption":
                    el = self.new_el(Role.CAPTION, container(), evidence=b.evidence, confidence=0.6,
                                     provenance=[self.prov("rule:caption-regex-unassociated")])
                    self.attach_spans(el, self._block_spans(b))
                else:
                    el = self.new_el(Role.P, container(), evidence=b.evidence, confidence=0.9,
                                     provenance=[self.prov("rule:paragraph-segmentation")])
                    self.attach_spans(el, self._block_spans(b))
            elif kind == "figure":
                current_list = []
                o = obj  # type: ignore[assignment]
                cap: Optional[Block] = o["caption"]  # type: ignore[index]
                parent = container()
                if cap is not None:
                    parent = self.new_el(Role.DIV, parent, provenance=[self.prov("rule:figure-caption-group")],
                                         attributes={"group": "figure"})
                fig = self.new_el(Role.FIGURE, parent, confidence=o["conf"], evidence=[Evidence(kind=o["rule"])],
                                  provenance=[self.prov(o["rule"])])
                for g in o["graphics"]:
                    self.consumed_graphics.discard(g.id)  # reserved during detection
                    self.attach_graphic(fig, g)
                for s in o["spans"]:
                    self.consumed_spans.discard(s.id)
                self.attach_spans(fig, o["spans"])
                fig.bbox = o["bbox"]
                if cap is not None and id(cap) not in captions_used:
                    captions_used.add(id(cap))
                    cel = self.new_el(Role.CAPTION, parent, caption_for=fig.id, evidence=cap.evidence, confidence=0.8,
                                      provenance=[self.prov("rule:caption-association")])
                    self.attach_spans(cel, self._block_spans(cap))
                    fig.caption_id = cel.id
                    if cap.lines[0].bbox.y0 > o["bbox"].y1:  # caption above figure: read caption first
                        parent.children.remove(cel.id); parent.children.insert(0, cel.id)
            elif kind == "table":
                current_list = []
                self._table(obj, container(), captions_used)  # type: ignore[arg-type]

    def _insert_pos(self, page: PageIR, bb: BBox, order_of_line: dict[str, int]) -> float:
        """Reading position for a non-text object: before the first line below it in the same column."""
        best = None
        for l in page.lines:
            if _x_overlap(l.bbox, bb) > 0 and l.bbox.y1 <= bb.y1 + 1 and l.bbox.cy < bb.cy:
                pos = order_of_line[l.id]
                best = pos if best is None else min(best, pos)
        if best is None:
            # after the last line above it that overlaps horizontally
            above = [order_of_line[l.id] for l in page.lines if l.bbox.cy > bb.cy and _x_overlap(l.bbox, bb) > 0]
            return (max(above) + 0.5) if above else (len(page.lines) + 0.5)
        return best - 0.5

    def _block_spans(self, b: Block) -> list[TextSpan]:
        out = []
        for l in b.all_lines:
            out.extend(self.spans[s] for s in l.span_ids)
        return out

    def _list_item(self, b: Block, container, current_list: list[tuple[float, Element]]) -> None:
        x = b.marker_x
        while current_list and x < current_list[-1][0] - 2:
            current_list.pop()
        if not current_list or x > current_list[-1][0] + 6:
            parent = container() if not current_list else self.elements[current_list[-1][1].children[-1]]
            numbering = _numbering(b.marker or "")
            lst = self.new_el(Role.L, parent, list_info=ListInfo(numbering=numbering, depth=len(current_list)),
                              provenance=[self.prov("rule:list-markers")], attributes={"ListNumbering": numbering})
            current_list.append((x, lst))
        lst = current_list[-1][1]
        li = self.new_el(Role.LI, lst, provenance=[self.prov("rule:list-item")])
        spans = self._block_spans(b)
        label = [spans[0]] if spans and (_marker(spans[0].text + " x") is not None or
                                         (b.marker is not None and spans[0].text == b.marker)) else []
        if label:
            lbl = self.new_el(Role.LBL, li, list_info=ListInfo(label=label[0].text), provenance=[self.prov("rule:list-label")])
            self.attach_spans(lbl, label)
        body = self.new_el(Role.LBODY, li, evidence=b.evidence, provenance=[self.prov("rule:list-body")])
        self.attach_spans(body, spans[len(label):])
        li.text = (label[0].text + " " if label else "") + body.text

    def _table(self, t: dict, parent: Element, captions_used: set[int]) -> None:
        cap: Optional[Block] = t["caption"]
        tbl = self.new_el(Role.TABLE, parent, table_shape=(t["nrows"], t["ncols"]), confidence=0.75,
                          provenance=[self.prov("rule:pdfplumber-ruled-table")], bbox=t["bbox"])
        if cap is not None and id(cap) not in captions_used:
            captions_used.add(id(cap))
            cel = self.new_el(Role.CAPTION, tbl, caption_for=tbl.id, provenance=[self.prov("rule:caption-association")])
            self.attach_spans(cel, self._block_spans(cap))
            tbl.caption_id = cel.id
        grid = sorted(t["grid"], key=lambda c: (c["row"], c["col"]))
        rows: dict[int, list[dict]] = defaultdict(list)
        for c in grid:
            rows[c["row"]].append(c)
        # header row heuristic: first row whose cells are all bold, or ruled-background first row
        first = rows.get(min(rows)) if rows else []
        header_row = bool(first) and all(all(s.bold for s in c["spans"]) for c in first if c["spans"])
        if not header_row and first:
            header_row = True  # default assumption for ruled tables: first row are column headers
            tbl.evidence.append(Evidence(kind="header_row_assumed", detail="first row of ruled table"))
        header_col = all(c["col"] != 0 or all(s.bold for s in c["spans"]) for r, cs in rows.items() if r != min(rows)
                         for c in cs if c["spans"]) and len(rows) > 2 and any(
            c["spans"] for r, cs in rows.items() if r != min(rows) for c in cs if c["col"] == 0)
        col_headers: dict[int, str] = {}
        row_headers: dict[int, str] = {}
        for r in sorted(rows):
            tr = self.new_el(Role.TR, tbl, provenance=[self.prov("rule:table-row")])
            for c in rows[r]:
                is_h = (header_row and r == min(rows)) or (header_col and c["col"] == 0)
                scope = "Column" if (header_row and r == min(rows)) else ("Row" if is_h else None)
                hdrs = []
                if not is_h:
                    if c["col"] in col_headers:
                        hdrs.append(col_headers[c["col"]])
                    if r in row_headers:
                        hdrs.append(row_headers[r])
                cell = self.new_el(Role.TH if is_h else Role.TD, tr, table_cell=TableCellInfo(
                    row=r, col=c["col"], row_span=c["rs"], col_span=c["cs"], is_header=is_h, scope=scope,
                    header_ids=hdrs), provenance=[self.prov("rule:table-cell")])
                for sp in c["spans"]:
                    self.consumed_spans.discard(sp.id)  # reserved during detection
                self.attach_spans(cell, sorted(c["spans"], key=lambda s: (-round(s.bbox.cy), s.bbox.x0)))
                if is_h and scope == "Column":
                    col_headers[c["col"]] = cell.id
                elif is_h:
                    row_headers[r] = cell.id
        for g in t["rules"]:
            art = self.new_el(Role.ARTIFACT, self.artifact_root, artifact=ArtifactInfo(type="Layout", reason="table ruling"),
                              provenance=[self.prov("rule:table-ruling-artifact")])
            self.consumed_graphics.discard(g.id)
            self.attach_graphic(art, g)

    # -- links ------------------------------------------------------------
    def attach_links(self) -> None:
        span_owner: dict[str, Element] = {}
        for el in self.elements.values():
            for r in el.content:
                if r.kind == "span":
                    span_owner[r.ref_id] = el
        for page in self.ir.pages:
            for a in page.annotations:
                if a.subtype != "Link":
                    continue
                inside = [s for s in page.spans if a.rect.contains_point(s.bbox.cx, s.bbox.cy, tol=1.0)]
                owners = {span_owner[s.id].id for s in inside if s.id in span_owner}
                in_artifact = any(self.elements[o].role == Role.ARTIFACT for o in owners)
                if in_artifact:  # artifacts have no children: standalone Link, the text stays an artifact
                    self.ir.add_issue("structure.link_in_artifact", "link annotation over artifact content; tagged "
                                      "as standalone Link", Severity.WARNING, stage="structure", page=page.index,
                                      requirement_ids=["OPE-07"])
                if inside and len(owners) == 1 and not in_artifact:
                    parent = self.elements[owners.pop()]
                    link = Element(id=self._id(), role=Role.LINK, parent_id=parent.id, source_adapter=self.adapter.name,
                                   provenance=[self.prov("rule:link-annotation-overlap")],
                                   attributes={"uri": a.uri, "dest": a.dest})
                    self.elements[link.id] = link
                    inside_ids = {s.id for s in inside}
                    moved = [r for r in parent.content if r.ref_id in inside_ids]
                    parent.content = [r for r in parent.content if r.ref_id not in inside_ids]
                    link.content = moved + [ContentRef(kind="annotation", ref_id=a.id, page=page.index,
                                                       seq=moved[0].seq if moved else 0)]
                    link.pages = [page.index]
                    link.text = _join([self.spans[r.ref_id] for r in moved])
                    link.bbox = a.rect
                    parent.children.append(link.id)
                else:
                    # link without (unambiguous) text: attach to the root as standalone Link
                    link = self.new_el(Role.LINK, self.root, provenance=[self.prov("rule:link-annotation-standalone")],
                                       attributes={"uri": a.uri, "dest": a.dest}, confidence=0.5, needs_review=True)
                    link.content = [ContentRef(kind="annotation", ref_id=a.id, page=page.index, seq=self.seq)]
                    self.seq += 1
                    link.pages = [page.index]
                    link.bbox = a.rect
                    if inside and not in_artifact:
                        self.ir.add_issue("structure.link_ambiguous", f"link {a.id} spans {len(owners)} elements",
                                          Severity.INFO, stage="structure", page=page.index, requirement_ids=["OPE-07"])

    def attach_remaining(self) -> None:
        """Any content not yet assigned: text -> P (never silently dropped); graphics -> artifact."""
        leftovers = 0
        for page in self.ir.pages:
            rest = [s for s in page.spans if s.id not in self.consumed_spans]
            if rest:
                leftovers += len(rest)
                el = self.new_el(Role.P, self.root, confidence=0.3, needs_review=True,
                                 provenance=[self.prov("rule:unassigned-text-fallback")])
                self.attach_spans(el, rest)
            span_owner_by_op: dict[int, Element] = {}
            for e in self.elements.values():
                for r in e.content:
                    if r.kind == "span" and r.page == page.index:
                        span_owner_by_op[self.spans[r.ref_id].op_index] = e
            for g in page.graphics:
                if g.id in self.consumed_graphics:
                    continue
                if g.kind == GraphicKind.FORM and g.op_start in span_owner_by_op:
                    # same Form XObject as text: one marked-content unit -> belongs to the text's element
                    self.attach_graphic(span_owner_by_op[g.op_start], g)
                    continue
                if g.id not in self.consumed_graphics:
                    el = self.new_el(Role.ARTIFACT, self.artifact_root, artifact=ArtifactInfo(
                        type="Layout", reason="unclassified vector graphic (rule, underline, border)"),
                        confidence=0.6, provenance=[self.prov("rule:residual-graphic-artifact")])
                    self.attach_graphic(el, g)
        if leftovers:
            self.ir.add_issue("structure.unassigned_text", f"{leftovers} spans not assigned by rules; tagged as P",
                              Severity.WARNING, stage="structure", requirement_ids=["PER-09"])

    def assign_reading_order(self) -> None:
        order = 0
        for el, _ in self.ir.walk():
            if el.role == Role.ARTIFACT:
                el.reading_order = None
                continue
            el.reading_order = order
            order += 1


# ------------------------------------------------------------------ helpers

def _inside(a: BBox, b: BBox, tol: float = 0.0) -> bool:
    return a.x0 >= b.x0 - tol and a.x1 <= b.x1 + tol and a.y0 >= b.y0 - tol and a.y1 <= b.y1 + tol


def _join(spans: list[TextSpan]) -> str:
    out = []
    for i, s in enumerate(spans):
        out.append(s.text)
        if i + 1 < len(spans):
            n = spans[i + 1]
            if s.space_after or n.page != s.page or abs(n.bbox.cy - s.bbox.cy) > 0.5 * s.font_size or \
                    n.bbox.x0 - s.bbox.x1 > 0.12 * s.font_size:
                out.append(" ")
    return "".join(out)


def _marker(text: str) -> Optional[str]:
    m = BULLET_RE.match(text)
    if m:
        return m.group(1)
    m = ENUM_RE.match(text)
    if m and len(text) > len(m.group(0)):
        return m.group(1)
    return None


def _numbering(marker: str) -> str:
    if BULLET_RE.match(marker + " "):
        return {"•": "Disc", "●": "Disc", "◦": "Circle", "○": "Circle", "▪": "Square", "■": "Square"}.get(marker, "Disc")
    core = marker.strip("().")
    if core.isdigit():
        return "Decimal"
    if re.fullmatch(r"[ivxlcdm]+", core):
        return "LowerRoman"
    if re.fullmatch(r"[IVXLCDM]+", core):
        return "UpperRoman"
    if core.islower():
        return "LowerAlpha"
    if core.isupper():
        return "UpperAlpha"
    return "Ordered"


def _x_overlap(a: BBox, b: BBox) -> float:
    return min(a.x1, b.x1) - max(a.x0, b.x0)


def _grow(b: BBox, d: float) -> BBox:
    return BBox(x0=b.x0 - d, y0=b.y0 - d, x1=b.x1 + d, y1=b.y1 + d)


def _dedupe(vals: list[float], reverse: bool = False, tol: float = 1.5) -> list[float]:
    out: list[float] = []
    for v in vals:
        if not out or abs(v - out[-1]) > tol:
            out.append(v)
    return out


def _nearest(edges: list[float], v: float) -> int:
    return min(range(len(edges)), key=lambda i: abs(edges[i] - v))


def _cluster(objs: list[GraphicObject], gap: float) -> list[list[GraphicObject]]:
    clusters: list[tuple[BBox, list[GraphicObject]]] = []
    for g in sorted(objs, key=lambda g: (g.bbox.x0, g.bbox.y0)):
        gb = _grow(g.bbox, gap)
        hit = [i for i, (b, _) in enumerate(clusters) if b.intersection_area(gb) > 0]
        if not hit:
            clusters.append((g.bbox, [g]))
            continue
        base_b, base_l = clusters[hit[0]]
        base_l.append(g)
        base_b = base_b.union(g.bbox)
        for i in sorted(hit[1:], reverse=True):
            b, l = clusters.pop(i)
            base_l.extend(l)
            base_b = base_b.union(b)
        clusters[hit[0]] = (base_b, base_l)
    return [l for _, l in clusters]
