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
TOC_MIN_ENTRIES = 3
# brochures (InDesign): "6 Grußworte", "11 Die Universität ..." - page number first, no leaders, each entry linked
TOC_LEAD_RE = re.compile(r"^\s*[0-9ivxlcdm]{1,4}\s+\S", re.I)
CAPTION_RE = re.compile(r"^\s*(figure|fig\.?|table|tab\.?|abbildung|abb\.|tabelle|chart|diagram|exhibit)\s*\d+[\.:]?", re.I)
ADDRESS_ONLY_RE = re.compile(r"^\s*(?:[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?:https?://|www\.)\S+|[\w-]+(?:\.[\w-]+)+/\S*)\s*$", re.I)
CAPTION_SENTENCE_RE = re.compile(r"^\s*(?i:figure|fig\.?|table|tab\.?|abbildung|abb\.|tabelle|chart|diagram|exhibit)\s*"
                                 r"\d+(?:\.\d+)*\s+[a-zäöüß]")
BULLET_RE = re.compile(r"^\s*([•◦▪▫‣⁃●○■□∙·\-–—*]|\(cid:\d+\)|[\uf0b7\uf0a7\uf076\uf0d8])\s+")
ENUM_RE = re.compile(r"^\s*(\(?(\d{1,3}|[a-zA-Z]|[ivxlcdm]{1,6}|[IVXLCDM]{1,6})[\.\)])\s+")
NUMBERED_HEADING_RE = re.compile(r"^\s*((\d+)(\.\d+)*)\.?\s+\S")
PAGE_NUM_RE = re.compile(r"^\s*(page\s*)?[-–—]?\s*\d{1,4}\s*[-–—]?\s*(of\s*\d+)?\s*$|^\s*seite\s*\d+", re.I)
BARE_NUM_RE = re.compile(r"^\s*(\d{1,3})\s+\S")
RUNNING_PNUM_RE = re.compile(r"^(?P<a>(?=[\d\ufffd]*\d)[\d\ufffd]{1,4})\s+(?P<ra>\D.*)$"
                             r"|^(?P<rb>.*\D)\s+(?P<b>(?=[\d\ufffd]*\d)[\d\ufffd]{1,4})$")
SENT_END_RE = re.compile(r"[\.\!\?:;]\s*[\"”’)]?\s*$")
SUBHEADING_SIZE_RATIO = 0.9
FIGURE_MAX_LABEL_TEXT = 150


class RuleStructureParams(AdapterParams):
    margin_ratio: float = 0.07
    heading_size_ratio: float = 1.12
    max_heading_lines: int = 3
    max_heading_chars: int = 160
    min_figure_area_ratio: float = 0.004
    detect_tables: bool = True
    offpage_artifacts: bool = True
    running_line_artifacts: bool = True
    vector_glyph_runs: bool = True
    chart_table_filter: bool = True
    footnotes: bool = True
    superior_digit_marks: bool = True
    footnote_continuations: bool = True
    sections: bool = True
    merge_continuations: bool = True
    vector_figure_min_paths: int = 4
    vector_figure_min_area: float = 2500.0
    # complex vector paths (logos) become candidate Figures for the VLM to confirm; off unless a VLM step follows
    vector_logo_candidates: bool = False
    toc_linked_entries: bool = True
    vector_logo_min_ops: int = 16


@dataclass
class Block:
    lines: list[Line]
    kind: str = "p"
    page: int = 0
    level: Optional[int] = None
    evidence: list[Evidence] = field(default_factory=list)
    marker: Optional[str] = None
    marker_x: float = 0.0
    continued_from: Optional["Block"] = None
    extra_lines: list[Line] = field(default_factory=list)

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
        self._list_meta: dict[str, tuple[str, float]] = {}
        self.chart_regions: list[tuple[int, BBox]] = []
        self._line_of_span: Optional[dict[str, Line]] = None
        self.body_size = self._body_size()

    # utils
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

    # analysis
    def analyze(self) -> None:
        ir = self.ir
        root = self.new_el(Role.DOCUMENT, None)
        self.root = root
        # Artifacts hang under the root in the IR; the writer never emits them as structure elements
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
        if self.p.footnotes:
            self.detect_footnotes()
            if self.FOOTNOTES_LAST:
                self._footnotes_after_page_text()
        ir.elements = self.elements
        ir.root_id = root.id
        self.assign_reading_order()
        self.settle_list_numbering()

    def settle_list_numbering(self) -> None:
        for el in list(self.elements.values()):
            if el.role != Role.L or el.list_info is None:
                continue
            labels = []
            for cid in el.children:
                li = self.elements.get(cid)
                for gid in (li.children if li else []):
                    g = self.elements.get(gid)
                    if g is not None and g.role == Role.LBL and g.list_info and g.list_info.label:
                        labels.append(g.list_info.label)
            new = list_numbering(labels, el.list_info.numbering)
            if new != el.list_info.numbering:
                self.ir.add_decision(stage="structure", rule="list.numbering.from_labels", outcome=new,
                                     reason=f"labels {labels[:6]}: not Roman numerals (was {el.list_info.numbering} "
                                            "from the first marker)", features={"element": el.id})
                el.list_info.numbering = new
                el.attributes["ListNumbering"] = new

    def _footnotes_after_page_text(self) -> None:
        moved = 0
        is_fn = lambda k: self.elements[k].role == Role.NOTE and "footnote_number" in self.elements[k].attributes  # noqa: E731
        for par in list(self.elements.values()):
            kids = par.children
            fns = [k for k in kids if is_fn(k) and len(self.elements[k].pages) == 1]
            for pg in sorted({self.elements[k].pages[0] for k in fns}):
                group = [k for k in fns if self.elements[k].pages[0] == pg]
                first = kids.index(group[0])
                rest = [k for k in kids if k not in group]
                anchor = None
                for j, k in enumerate(rest):
                    e = self.elements[k]
                    if e.role == Role.ARTIFACT or is_fn(k) or not e.pages:
                        continue
                    if e.pages[0] == pg and (j >= first or anchor is not None):
                        anchor = j
                    elif e.pages[0] > pg and anchor is not None:
                        break
                nums = [self.elements[k].attributes.get("footnote_number") for k in group]
                if all(str(n).isdigit() for n in nums):
                    group = [k for _, k in sorted(zip([int(n) for n in nums], group), key=lambda t: t[0])]
                at = (anchor + 1) if anchor is not None else min(first, len(rest))
                new_kids = rest[:at] + group + rest[at:]
                if new_kids != kids:
                    moved += 1
                    kids[:] = new_kids
        if moved:
            self.ir.add_decision(stage="structure", rule="footnote.order.after_page_text", outcome=f"{moved} groups",
                                 reason="footnotes at a column foot follow the running text of their page (D68)")

    def _superior_digits(self, page: PageIR, s: TextSpan) -> bool:
        if not self.p.superior_digit_marks or not s.text.strip().isdigit():
            return False
        n = len(s.text.strip())
        if (s.bbox.x1 - s.bbox.x0) / n > 0.4 * s.font_size:
            return False
        if self._line_of_span is None:
            self._line_of_span = {sid: ln for ln in (l for p in self.ir.pages for l in p.lines) for sid in ln.span_ids}
        ln = self._line_of_span.get(s.id)
        if ln is None:
            return False
        i = ln.span_ids.index(s.id)
        if i == 0:
            return False
        prev = self.spans.get(ln.span_ids[i - 1])
        return prev is not None and abs(prev.bbox.x1 - s.bbox.x0) <= 0.6 and bool(prev.text.strip()) \
            and not prev.text.strip()[-1].isdigit()

    def _footnote_continuations(self) -> None:
        body = self.body_size or 10.0
        num_re = re.compile(r"(\d{1,3})[.)]?")
        if self._line_of_span is None:
            self._line_of_span = {sid: ln for ln in (l for p in self.ir.pages for l in p.lines) for sid in ln.span_ids}

        def refs_of(e):
            return sorted((r for r in e.content if r.kind == "span" and r.ref_id in self.spans), key=lambda r: r.seq)

        for parent in list(self.elements.values()):
            kids = parent.children
            i = 1
            while i < len(kids):
                e, prev = self.elements.get(kids[i]), self.elements.get(kids[i - 1])
                ok = (e is not None and prev is not None and e.role == Role.P and prev.role == Role.P
                      and not e.children and not prev.children and len(e.pages) == 1 and e.pages == prev.pages
                      and e.bbox is not None and prev.bbox is not None)
                if not ok:
                    i += 1
                    continue
                er, pr = refs_of(e), refs_of(prev)
                sp, pp = [self.spans[r.ref_id] for r in er], [self.spans[r.ref_id] for r in pr]
                if not sp or len(pp) < 2 or not num_re.fullmatch(pp[0].text.strip()) or num_re.fullmatch(sp[0].text.strip()):
                    i += 1
                    continue
                size, psize = median(x.font_size for x in sp), median(x.font_size for x in pp[1:])
                label_x = pp[0].bbox.x0
                if (size > 0.92 * body or abs(size - psize) > 0.3 or not (label_x + 4 <= sp[0].bbox.x0 <= prev.bbox.x1)
                        or e.bbox.y1 > prev.bbox.y0 + 1 or prev.bbox.y0 - e.bbox.y1 > 1.6 * size
                        or SENT_END_RE.search(prev.text or "")):
                    i += 1
                    continue
                cut = len(er)
                for k in range(1, len(sp)):
                    ln, pln = self._line_of_span.get(sp[k].id), self._line_of_span.get(sp[k - 1].id)
                    if ln is not None and ln is not pln and num_re.fullmatch(sp[k].text.strip()) \
                            and sp[k].bbox.x0 <= label_x + 2:
                        cut = k
                        break
                prev.content = list(prev.content) + list(er[:cut])
                moved = pp + sp[:cut]
                prev.text, prev.bbox = _join(moved), BBox.union_all([x.bbox for x in moved])
                self.ir.add_decision(stage="structure", rule="structure.footnote_continuation", outcome=prev.id,
                                     reason=f"'{_join(sp[:cut])[:40]}' continues '{(prev.text or '')[:30]}'",
                                     features={"page": e.pages[0], "moved_spans": cut})
                rest = er[cut:]
                others = [r for r in e.content if not (r.kind == "span" and r.ref_id in self.spans)]
                if rest or others:
                    e.content = others + list(rest)
                    if rest:
                        rs = [self.spans[r.ref_id] for r in rest]
                        e.text, e.bbox = _join(rs), BBox.union_all([x.bbox for x in rs])
                    i += 1
                else:
                    kids.pop(i)
                    del self.elements[e.id]

    def detect_footnotes(self) -> None:
        """Footnotes in untagged documents: a smaller paragraph (median <= 0.92 of body) in the footnote area that
        starts with n is a Note if n is superscript or exactly one superscript mark n stands above it on the page.
        Paragraphs holding several footnotes are split; found marks are kept for navigation_links."""
        if self.p.footnote_continuations:
            self._footnote_continuations()
        body = self.body_size or 10.0
        mark_owner = {r.ref_id for e in self.elements.values() if e.role != Role.ARTIFACT
                      for r in e.content if r.kind == "span"}
        artifact_spans = {r.ref_id for e in self.elements.values() if e.role == Role.ARTIFACT
                          for r in e.content if r.kind == "span"}
        num_re = re.compile(r"(\d{1,3})[.)]?")
        for e in list(self.elements.values()):
            if e.role != Role.P or len(e.pages) != 1 or e.children or e.bbox is None:
                continue
            page = self.ir.pages[e.pages[0]]
            refs = sorted((r for r in e.content if r.kind == "span" and r.ref_id in self.spans), key=lambda r: r.seq)
            sp = [self.spans[r.ref_id] for r in refs]
            if len(sp) < 2 or not num_re.fullmatch(sp[0].text.strip()):
                continue
            text_size = median(s.font_size for s in sp[1:])
            if text_size > 0.92 * body:
                continue
            if any(s.bbox.y1 < e.bbox.y0 - 1 and s.font_size >= 0.95 * body and s.id not in artifact_spans
                   and len(s.text.strip()) > 3 for s in page.spans):
                continue
            own = {s.id for s in sp}

            def marks_for(num: str) -> list[TextSpan]:
                return [s for s in page.spans if s.id not in own and s.id not in artifact_spans
                        and s.text.strip() == num and s.bbox.y0 > e.bbox.y1 and s.id in mark_owner
                        and (s.font_size <= 0.8 * body or self._superior_digits(page, s))]
            # split at the first run and at each line-start number that is superscript or has one mark on the page
            starts = [0]
            for i in range(1, len(sp)):
                s, prev = sp[i], sp[i - 1]
                m = num_re.fullmatch(s.text.strip())
                if (m and s.bbox.x0 <= e.bbox.x0 + 2.0 and abs(prev.bbox.cy - s.bbox.cy) > 0.5 * text_size
                        and (s.font_size <= 0.8 * text_size
                             or (self.p.superior_digit_marks and len(marks_for(m.group(1))) == 1))):
                    starts.append(i)
            segments = [(starts[k], starts[k + 1] if k + 1 < len(starts) else len(sp)) for k in range(len(starts))]
            notes = []
            for k, (i0, i1) in enumerate(segments):
                lab = sp[i0]
                num = num_re.fullmatch(lab.text.strip()).group(1)
                marks = marks_for(num)
                superscript = lab.font_size <= 0.8 * text_size
                if i1 - i0 < 2 or not (superscript or len(marks) == 1):
                    notes = []
                    break
                notes.append((i0, i1, num, marks[0] if len(marks) == 1 else None))
            if not notes:
                continue
            parent = self.elements.get(e.parent_id) if e.parent_id else None
            for k, (i0, i1, num, mark) in enumerate(notes):
                if k == 0:
                    note = e
                    note.role = Role.NOTE
                else:
                    note = Element(id=self._id(), role=Role.NOTE, parent_id=e.parent_id, pages=list(e.pages),
                                   source_adapter=self.adapter.name, confidence=e.confidence)
                    self.elements[note.id] = note
                    if parent is not None:
                        parent.children.insert(parent.children.index(e.id) + k, note.id)
                part = refs[i0:i1]
                note.content = list(part[1:])
                note.text = _join(sp[i0 + 1:i1])
                note.bbox = BBox.union_all([s.bbox for s in sp[i0:i1]])
                lbl = self.new_el(Role.LBL, note, confidence=0.8, provenance=[self.prov("rule:footnote-number")])
                lbl.content.append(part[0])
                lbl.pages, lbl.text, lbl.bbox = list(e.pages), sp[i0].text, sp[i0].bbox
                note.children = [lbl.id]
                note.attributes["footnote_number"] = num
                if mark is not None:
                    note.attributes["footnote_mark"] = mark.id
                note.evidence.append(Evidence(kind="footnote", value=num,
                                              detail="small print in the footnote area, number "
                                                     + ("superscript" if mark is None else "with a mark above")))
                self.ir.add_decision(stage="structure", rule="structure.footnote", outcome="Note",
                                     reason=f"footnote {num}: '{note.text[:40]}'",
                                     features={"page": page.index, "element": note.id,
                                               "mark": mark.id if mark is not None else None})

    # -- artifacts --------------------------------------------------------
    @staticmethod
    def visible_box(page) -> BBox:
        """The visible page area (crop box within the media box) in the IR's page coordinates. Rotated pages and
        crop boxes that cannot be mapped fall back to the whole page."""
        full = BBox(x0=0.0, y0=0.0, x1=page.width, y1=page.height)
        try:
            mb, cb = page.mediabox, page.cropbox or page.mediabox
            if page.rotation % 360:
                return full
            b = BBox(x0=max(cb[0], mb[0]) - mb[0], y0=max(cb[1], mb[1]) - mb[1],
                     x1=min(cb[2], mb[2]) - mb[0], y1=min(cb[3], mb[3]) - mb[1])
            return b if b.x1 > b.x0 and b.y1 > b.y0 else full
        except Exception:  # noqa: BLE001
            return full

    def detect_offpage(self) -> None:
        """Content drawn completely outside the visible page (e.g. the other half of a cut spread) becomes Artifact."""
        tol = 1.0
        for page in self.ir.pages:
            vis = self.visible_box(page)

            def outside(b: BBox) -> bool:
                return (b.x1 <= vis.x0 + tol or b.x0 >= vis.x1 - tol or b.y1 <= vis.y0 + tol or b.y0 >= vis.y1 - tol)
            spans = [s for s in page.spans if s.id not in self.consumed_spans and outside(s.bbox)]
            graphics = [g for g in page.graphics if g.id not in self.consumed_graphics and outside(g.bbox)]
            if not spans and not graphics:
                continue
            reason = f"outside the visible page area ({len(spans)} spans, {len(graphics)} graphics)"
            el = self.new_el(Role.ARTIFACT, self.artifact_root, artifact=ArtifactInfo(type="Layout", reason=reason),
                             confidence=0.95, evidence=[Evidence(kind="outside_page", detail=reason)],
                             provenance=[self.prov("rule:artifact-outside-page")])
            self.attach_spans(el, spans)
            for g in graphics:
                self.attach_graphic(el, g)
            self.ir.add_issue("structure.content_outside_page", f"page {page.index + 1}: {reason} tagged as Artifact",
                              Severity.INFO, stage="structure", page=page.index)

    def _running_line(self, page, ln: Line, text: Optional[str] = None, size_factor: float = 1.05) -> bool:
        m = RUNNING_PNUM_RE.match((text or ln.text).strip())
        if not m:
            return False
        num = m.group("a") or m.group("b")
        rest = (m.group("ra") or m.group("rb") or "").strip()
        if num.startswith("0") or re.fullmatch(r"(19|20)\d\d", num) or SENT_END_RE.search(rest):
            return False
        h = page.height
        def cy(o):
            return (o.bbox.y0 + o.bbox.y1) / 2
        top = cy(ln) > h * (1 - self.p.margin_ratio)
        same_band = [o for o in page.lines if (cy(o) > h * (1 - self.p.margin_ratio)) == top
                     and (cy(o) < h * self.p.margin_ratio or cy(o) > h * (1 - self.p.margin_ratio))]
        if len(same_band) > 2:
            return False
        words = rest.split()
        if not 1 <= len(words) <= 12 or sum(c.isalpha() for c in rest) < 0.6 * len(rest.replace(" ", "")):
            return False
        if re.fullmatch(r"(?:chapter|kapitel|part|teil|section|abschnitt)\s+[\divxlc]+", rest, re.I):
            size_factor = max(size_factor, 1.25)
        if self.body_size and ln.font_size > self.body_size * size_factor:
            return False
        others = [o for o in page.lines if o is not ln and h * self.p.margin_ratio <= (o.bbox.y0 + o.bbox.y1) / 2
                  <= h * (1 - self.p.margin_ratio)]
        if not others:
            return True
        gap = min(max(o.bbox.y0 - ln.bbox.y1, ln.bbox.y0 - o.bbox.y1) for o in others)
        return gap >= max(ln.font_size, ln.bbox.y1 - ln.bbox.y0)

    def detect_artifacts(self) -> None:
        ir = self.ir
        if self.p.offpage_artifacts:
            self.detect_offpage()
        band: dict[str, list[tuple[int, Line]]] = defaultdict(list)
        band_lines: dict[int, list[Line]] = defaultdict(list)
        for page in ir.pages:
            h = page.height
            outer = (max(page.lines, key=lambda l: l.bbox.y1, default=None), min(page.lines, key=lambda l: l.bbox.y0,
                                                                                 default=None))
            for ln in page.lines:
                top = ln.bbox.y0 > h * (1 - self.p.margin_ratio)
                bottom = ln.bbox.y1 < h * self.p.margin_ratio
                if not (top or bottom) and (PAGE_NUM_RE.match(ln.text) or RUNNING_PNUM_RE.match(ln.text.strip())):
                    cy = (ln.bbox.y0 + ln.bbox.y1) / 2
                    top, bottom = cy > h * (1 - self.p.margin_ratio), cy < h * self.p.margin_ratio
                    if not (top or bottom) and self.p.running_line_artifacts:
                        top = ln is outer[0] and cy > h * (1 - 1.5 * self.p.margin_ratio)
                        bottom = ln is outer[1] and cy < h * 1.5 * self.p.margin_ratio
                if not (top or bottom):
                    continue
                key = ("T" if top else "B") + re.sub(r"\d+", "#", ln.text.strip().lower())
                band[key].append((page.index, ln))
                band_lines[page.index].append(ln)
        n_pages = len(ir.pages)
        for key, items in band.items():
            pages = {pi for pi, _ in items}
            for pi, ln in items:
                is_pnum = bool(PAGE_NUM_RE.match(ln.text))
                repeated = len(pages) >= 2 or n_pages == 1 and False
                running = (self.p.running_line_artifacts and not (is_pnum or repeated)
                           and self._running_line(ir.pages[pi], ln))
                if self.p.running_line_artifacts and not (is_pnum or repeated or running):
                    cy = (ln.bbox.y0 + ln.bbox.y1) / 2
                    for o in band_lines[pi]:
                        if o is not ln and PAGE_NUM_RE.match(o.text) and \
                                abs((o.bbox.y0 + o.bbox.y1) / 2 - cy) <= 0.5 * max(o.font_size, ln.font_size):
                            far = abs((o.bbox.x0 + o.bbox.x1) - (ln.bbox.x0 + ln.bbox.x1)) / 2 > 0.3 * ir.pages[pi].width
                            running = self._running_line(ir.pages[pi], ln, text=f"{ln.text.strip()} {o.text.strip()}",
                                                         size_factor=1.25 if far else 1.05)
                            break
                if not (is_pnum or repeated or running):
                    continue
                sub = "Header" if key.startswith("T") else "Footer"
                reason = ("page-number pattern" if is_pnum else f"repeated on {len(pages)} pages" if repeated
                          else "running title with page number") + f" in {sub.lower()} band"
                el = self.new_el(Role.ARTIFACT, self.artifact_root, artifact=ArtifactInfo(
                    type="Pagination", subtype=sub if not is_pnum else "Footer" if sub == "Footer" else "Header", reason=reason),
                    confidence=0.9 if repeated else 0.75,
                    evidence=[Evidence(kind="margin_band", value=sub, detail=reason)],
                    provenance=[self.prov("rule:artifact-margin-band")])
                self.attach_spans(el, [self.spans[s] for s in ln.span_ids])
        # /Artifact marks inside a form XObject (running headers/footers): a Do cannot be split, so keep the
        # mark when every span of that Do carries it (PDF/UA-1 7.1-1/-2)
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
                    if self.p.chart_table_filter and _chart_like(grid):
                        self.chart_regions.append((page.index, tb))
                        self.ir.add_decision(stage="structure", rule="table.chart_rejected", outcome="not_a_table",
                                             reason=f"{len(grid) - filled} of {len(grid)} cells empty, the others hold "
                                                    "only numbers (chart gridlines and data labels)",
                                             features={"page": page.index, "cells": len(grid), "filled": filled})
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
                continue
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
                    # do not swallow body text (boxed paragraphs, info boxes); text in a Figure cannot reflow (PER-20)
                    if sum(len(s.text) for s in inside) > 400 or len(sentences) >= 2 or \
                            (crossing and len(crossing) >= 0.3 * len(inside)):
                        continue
                    chart = any(pg == page.index and r.intersection_area(bb) >= 0.5 * max(r.area, 1e-6)
                                for pg, r in self.chart_regions)
                    if len(" ".join(s.text.strip() for s in inside)) > FIGURE_MAX_LABEL_TEXT and not chart:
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
                        continue
                    if any(g.kind in (GraphicKind.IMAGE, GraphicKind.INLINE_IMAGE) and
                           g.bbox.intersection_area(bb) >= 0.1 * bb.area for g in page.graphics):
                        # a shape around photos: the VLM would describe the photos, not the shape
                        continue
                    # the candidate takes no text: if it goes back to an artifact, its text must stay tagged as before
                    out[page.index].append({"bbox": bb, "graphics": cl, "spans": [], "rule": "rule:vector-logo-candidate",
                                            "conf": 0.4, "caption": None, "candidate": True})
                    for g in cl:
                        self.consumed_graphics.add(g.id)
            if self.p.vector_glyph_runs:
                for run in self._glyph_runs(page):
                    bb = BBox.union_all([g.bbox for g in run])
                    out[page.index].append({"bbox": bb, "graphics": run, "spans": [], "rule": "rule:vector-glyph-run-figure",
                                            "conf": 0.5, "caption": None})
                    for g in run:
                        self.consumed_graphics.add(g.id)
        return out

    def _glyph_runs(self, page: PageIR) -> list[list[GraphicObject]]:
        body = self.body_size or 10.0
        h = page.height
        if not page.spans:
            return []
        paths = [g for g in page.graphics if g.id not in self.consumed_graphics and g.kind == GraphicKind.PATH]
        small = [cl for cl in _cluster(paths, gap=6.0)
                 if all(g.bbox.y1 - g.bbox.y0 <= 1.6 * body and g.bbox.x1 - g.bbox.x0 <= 2.5 * body for g in cl)]
        boxes = [(BBox.union_all([g.bbox for g in cl]), cl) for cl in small]
        boxes.sort(key=lambda t: (-t[0].y1, t[0].x0))
        runs: list[tuple[BBox, list[GraphicObject]]] = []
        for bb, cl in boxes:
            for k, (rb, rl) in enumerate(runs):
                ov = min(rb.y1, bb.y1) - max(rb.y0, bb.y0)
                gap = max(bb.x0 - rb.x1, rb.x0 - bb.x1)
                if ov >= 0.5 * min(rb.y1 - rb.y0, bb.y1 - bb.y0) and gap <= 3 * body:
                    runs[k] = (BBox.union_all([rb, bb]), rl + cl)
                    break
            else:
                runs.append((bb, list(cl)))
        out = []
        for rb, rl in runs:
            if len(rl) < self.p.vector_figure_min_paths or sum(g.is_line for g in rl) > len(rl) / 3:
                continue
            if rb.x1 - rb.x0 < 2 * body or rb.y1 - rb.y0 > 3.5 * body:
                continue
            if rb.y0 > h * (1 - self.p.margin_ratio) or rb.y1 < h * self.p.margin_ratio:
                continue
            if any(s.id not in self.consumed_spans and rb.contains_point(s.bbox.cx, s.bbox.cy) for s in page.spans):
                continue
            out.append(rl)
        return out

    # -- paragraph segmentation ------------------------------------------
    LIST_FIXES = True
    CENTRED_LISTS = True
    NUMBERED_RUNS = True
    PARA_INDENT = True
    SIDE_CAPTIONS = True
    FOOTNOTES_LAST = True
    KEY_FIGURES = True
    SUBHEADING_FIX = True

    def _wrapped_marker_line(self, cur: list[Line], ln: Line) -> bool:
        """A line that looks like a list item but continues a wrapped paragraph ("... zum" / "200. Mal. ...")."""
        if not cur or _marker(cur[0].text) is not None:
            return False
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

    def _numbered_runs(self, blocks_by_page: dict[int, list[Block]], heading_blocks: list[Block]) -> None:
        for pi, blocks in blocks_by_page.items():
            cand = []
            for i, b in enumerate(blocks):
                m = _marker(b.lines[0].text) if b.kind in ("heading", "list_item") else None
                cls = self._marker_class(m) if m else None
                if cls not in ("num", "alpha"):
                    continue
                cand.append((i, b, m, cls, self._marker_value(m, cls), b.lines[0].bbox.x0))
            for k, (i, b, m, cls, val, x) in enumerate(cand):
                if b.kind != "heading" or val is None:
                    continue
                prev = cand[k - 1] if k > 0 else None
                nxt = cand[k + 1] if k + 1 < len(cand) else None

                def fits(o, want):
                    return o is not None and o[3] == cls and o[4] == want and abs(o[5] - x) <= 6
                # a run of numbered headings ("1. Einleitung", "2. Methode") has no list item beside it: it stays
                if not ((fits(prev, val - 1) and prev[1].kind == "list_item") or
                        (fits(nxt, val + 1) and nxt[1].kind == "list_item")):
                    continue
                b.kind = "list_item"
                b.marker = m
                b.marker_x = x
                b.level = None
                b.evidence.append(Evidence(kind="numbered_run_item", value=m,
                                           detail="numbered like its neighbouring list items at the same indent"))
                heading_blocks[:] = [h for h in heading_blocks if h is not b]

    def _key_figures(self, blocks_by_page: dict[int, list[Block]], heading_blocks: list[Block]) -> None:
        for blocks in blocks_by_page.values():
            run: list[tuple[Block, float]] = []

            def flush():
                nums = [v for _, v in run]
                if len(run) >= 3 and not any(abs(b - a - 1) < 1e-9 or abs(b - a - 0.1) < 1e-9
                                             for a, b in zip(nums, nums[1:])):
                    for b, _ in run:
                        b.kind = "p"
                        b.level = None
                        b.evidence.append(Evidence(kind="key_figure", value=b.text[:40],
                                                   detail="run of headings starting with unrelated numbers"))
                        heading_blocks[:] = [h for h in heading_blocks if h is not b]
                run.clear()

            for b in blocks:
                m = re.match(r"^\s*(\d{1,3}(?:[.,]\d{3})*|\d+)(?:[.,]\d+)?\s+\D", b.text) if b.kind == "heading" else None
                if m and len(b.text) <= 60:
                    run.append((b, float(m.group(1).replace(".", "").replace(",", ""))))
                elif b.kind == "heading" and b.text.rstrip().endswith(":") and run:
                    continue
                else:
                    flush()
            flush()

    def _isolated_enumerations(self, blocks_by_page: dict[int, list[Block]]) -> None:
        """A single numbered/lettered/dash item needs a sibling of the same kind at the same indent or the previous/next
        number nearby (also on a neighbouring page); otherwise it is text ("23. Juni 2026"). Bullet glyphs keep
        single-item lists."""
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
                continue
            b.kind = "p"
            b.evidence.append(Evidence(kind="isolated_enumeration", value=b.marker,
                                       detail="no second item of the same kind nearby: treated as text"))

    def _max_line_gap(self, prev: Line, ln: Line) -> float:
        """Largest gap (in font-size units) that still continues the block.

        Body text: 0.45. Display lines of the same size (both bold or >= 1.25 x body) allow more leading so that
        multi-line titles stay one block. Numbered headings ("§ 2", "2.") and labels ending in ":" always start a
        new block."""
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
        for li, ln in enumerate(clean):
            if cur:
                prev = cur[-1]
                gap = prev.bbox.y0 - ln.bbox.y1
                new = False
                if _x_overlap(prev.bbox, ln.bbox) <= 0 or gap < -0.5 * ln.font_size:
                    new = True
                elif self.PARA_INDENT and self._first_line_indent(cur, ln, clean[li + 1] if li + 1 < len(clean) else None):
                    new = True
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

    @staticmethod
    def _first_line_indent(cur: list[Line], ln: Line, nxt: Optional[Line]) -> bool:
        em = max(ln.font_size, 1.0)
        xs = sorted(l.bbox.x0 for l in cur)
        left = xs[0]
        if sum(1 for x in xs if abs(x - left) <= 1.0) < 2:
            return False
        indent = ln.bbox.x0 - left
        if not (0.8 * em <= indent <= 4.0 * em):
            return False
        prev = cur[-1]
        right = max(l.bbox.x1 for l in cur)
        ends = bool(re.search(r"[.!?:][\"'”’»)\]]*\s*$", prev.text.strip())) or prev.bbox.x1 < right - 0.1 * (right - left)
        if not ends:
            return False
        if nxt is not None and _x_overlap(ln.bbox, nxt.bbox) > 0 and 0 <= ln.bbox.y0 - nxt.bbox.y1 < 2 * em:
            return abs(nxt.bbox.x0 - left) <= 1.5
        return True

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
                if CAPTION_RE.match(text) and len(text) < 400 and not CAPTION_SENTENCE_RE.match(text):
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
                if is_heading and self.KEY_FIGURES and ADDRESS_ONLY_RE.match(text):
                    is_heading = False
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
        if self.NUMBERED_RUNS:
            self._numbered_runs(blocks_by_page, heading_blocks)
        if self.KEY_FIGURES:
            self._key_figures(blocks_by_page, heading_blocks)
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
            anchor = None
            for b in ordered:
                if prev_b is None or pos[id(b)] != pos[id(prev_b)] + 1:
                    anchor = None
                lvl = b.level - shift
                if lvl < 1:
                    # styles larger than the first heading become H1; within consecutive headings a clearly smaller
                    # one becomes a subheading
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
            seq[i + 1] = a

    def associate_captions(self, blocks_by_page, figures_by_page, tables_by_page) -> None:
        """Pairs captions with figures/tables per page, nearest pair first.

        All pairs within the distance limit are assigned by increasing distance (ties in reading order), each caption
        and object at most once."""
        for pi, blocks in blocks_by_page.items():
            pairs = []
            for order, b in enumerate(blocks):
                if b.kind != "caption":
                    continue
                is_table_cap = b.text.strip().lower().startswith(("table", "tab", "tabelle"))
                cands = (tables_by_page.get(pi, []) if is_table_cap else figures_by_page.get(pi, []))
                for oi, obj in enumerate(cands):
                    if obj["caption"] is not None or obj.get("candidate"):
                        continue
                    ob = obj["bbox"]
                    if _x_overlap(ob, b.bbox) <= 0:
                        y_ov = min(ob.y1, b.bbox.y1) - max(ob.y0, b.bbox.y0)
                        gap = max(b.bbox.x0 - ob.x1, ob.x0 - b.bbox.x1)
                        if self.SIDE_CAPTIONS and y_ov >= 0.8 * (b.bbox.y1 - b.bbox.y0) and 0 <= gap <= 3 * self.body_size:
                            pairs.append((gap + 4 * self.body_size, order, oi, b, obj))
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
        current_list: list[tuple[float, Element]] = []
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
                    for line in b.all_lines:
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
                    self.consumed_graphics.discard(g.id)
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
                    if cap.lines[0].bbox.y0 > o["bbox"].y1:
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
        spans = self._block_spans(b)
        mk = _marker_key(b.marker or "")
        body_x = min((sp.bbox.x0 for sp in spans[1:]), default=x)
        meta = self._list_meta
        while current_list and x < current_list[-1][0] - 2:
            if self.CENTRED_LISTS and len(current_list) == 1 and meta.get(current_list[-1][1].id, ("", 0.0))[0] == mk:
                break
            current_list.pop()
        deeper = bool(current_list) and x > current_list[-1][0] + 6
        if deeper and self.CENTRED_LISTS:
            pmk, pbody = meta.get(current_list[-1][1].id, ("", 0.0))
            deeper = mk != pmk or body_x > pbody + 6
        if not current_list or deeper:
            parent = container() if not current_list else self.elements[current_list[-1][1].children[-1]]
            numbering = _numbering(b.marker or "")
            lst = self.new_el(Role.L, parent, list_info=ListInfo(numbering=numbering, depth=len(current_list)),
                              provenance=[self.prov("rule:list-markers")], attributes={"ListNumbering": numbering})
            current_list.append((x, lst))
            meta[lst.id] = (mk, body_x)
        lst = current_list[-1][1]
        li = self.new_el(Role.LI, lst, provenance=[self.prov("rule:list-item")])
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
            header_row = True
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
                    self.consumed_spans.discard(sp.id)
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
                if in_artifact:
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


# helpers

def _inside(a: BBox, b: BBox, tol: float = 0.0) -> bool:
    return a.x0 >= b.x0 - tol and a.x1 <= b.x1 + tol and a.y0 >= b.y0 - tol and a.y1 <= b.y1 + tol


NUMBER_CELL = re.compile(r"^[\s\d.,%+\-\u2013\u2212()]+$")


def _chart_like(grid: list[dict]) -> bool:
    filled = [c for c in grid if c["spans"]]
    if len(grid) < 12 or len(filled) > 0.3 * len(grid):
        return False
    return all(NUMBER_CELL.match(" ".join(s.text for s in c["spans"])) for c in filled)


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


def _marker_key(marker: str) -> str:
    """Marker shape for comparing list levels: "1." and "12." -> "#.", "a)" -> "a)", "(iv)" -> "(a)", "•" -> "•"."""
    m = re.sub(r"\d+", "#", marker.strip())
    return re.sub(r"[a-zA-Z]+", "a", m)


def heading_veto(text: str, evidence_kinds: set) -> Optional[str]:
    if "key_figure" in evidence_kinds:
        return "key figure of an info box (D68)"
    if sum(ch.isalpha() for ch in text) < 2:
        return "fewer than two letters"
    if ADDRESS_ONLY_RE.match(text or ""):
        return "only an address"
    return None


ROMAN_RE = re.compile(r"(?i)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})")


def list_numbering(labels: list[str], first: str) -> str:
    if first not in ("LowerRoman", "UpperRoman"):
        return first
    cores = [lb.strip().strip("().").strip() for lb in labels if lb and lb.strip().strip("().").strip()]
    if not cores:
        return first
    if not all(c.isalpha() for c in cores):
        # mixed letter/number labels: the majority decides
        digits = sum(1 for c in cores if c.isdigit())
        return "Decimal" if digits > len(cores) - digits else first
    if any(len(c) > 1 and ROMAN_RE.fullmatch(c) for c in cores) and all(ROMAN_RE.fullmatch(c) for c in cores):
        return first
    if all(len(c) == 1 for c in cores):
        return "LowerAlpha" if cores[0].islower() else "UpperAlpha"
    return first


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
