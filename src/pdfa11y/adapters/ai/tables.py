"""GenAI table structure (hybrid): an LLM groups the text segments of a page into table cells (D31).

The rule-based detector only finds tables whose cells are drawn with lines in both directions (pdfplumber
``lines``). Here the LLM receives the page's text segments (words of a line, split at large gaps) with IDs and
positions and answers with tables whose cells list segment IDs; it cannot introduce text. A proposal becomes a Table
only if every check below passes; otherwise the structure stays as the rules left it.

* IDs exist and are used once; >= 2 rows and >= 2 columns; confidence >= ``min_confidence``; at least one data cell
  (not every cell a header).
* Geometry: rows run top to bottom, cells of a row left to right without horizontal overlap.
* Owners: all segments belong to paragraphs or list parts (P, Span, LI, Lbl, LBody), never to headings, links,
  captions, figures or artifacts - or all of them to one existing Table (see below).
* A drawn cue: a ruling line or fill that spans >= ``min_rule_coverage`` of the table width inside it, or a
  caption "Table/Tabelle N" next to it, or the table lies in a raster image (scanned page). In the experiment of
  2026-11-12 (technology-benchmark.md 14) this kept all 5 reference tables of GPT.pdf and removed the one false
  positive (a two-column link list without lines).
* An existing (rule) table is restructured only if the proposal covers exactly its text and has the same number of
  rows, and every header position of the rule version stays a header: then only header cells and merged cells change.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Optional

from pydantic import BaseModel, Field

from pdfa11y.adapters.ai import prompts as P
from pdfa11y.adapters.ai.base import AIBudgetExceeded, AIError, AIImage, AIRequest, AIUnavailable
from pdfa11y.adapters.ai.parallel import NotSent, call_all
from pdfa11y.adapters.structure.rule_based import _join
from pdfa11y.adapters.structure.tree_ops import assign_reading_order, resequence_content
from pdfa11y.ir.models import (
    BBox, ContentRef, DocumentIR, Element, Evidence, GraphicKind, Role, Severity, TableCellInfo, TextSpan,
)
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

TABLE_CAPTION_RE = re.compile(r"^\s*(table|tab\.?|tabelle)\s*\d+", re.I)
OWNER_ROLES = {Role.P, Role.SPAN, Role.LI, Role.LBL, Role.LBODY}
LIST_ROLES = {Role.LI, Role.LBL, Role.LBODY, Role.L}


class CellOut(BaseModel):
    ids: list[str] = Field(default_factory=list)
    header: bool = False
    colspan: int = 1
    rowspan: int = 1


class RowOut(BaseModel):
    cells: list[CellOut] = Field(default_factory=list)


class TableOut(BaseModel):
    confidence: float = Field(ge=0, le=1, default=0.5)
    rows: list[RowOut] = Field(default_factory=list)


class PageTablesOut(BaseModel):
    tables: list[TableOut] = Field(default_factory=list)


class GenAITablesParams(AdapterParams):
    min_confidence: float = 0.7
    min_rule_coverage: float = 0.6  # a drawn line/fill must span >= 60 % of the table width
    caption_distance_pt: float = 40.0
    segment_gap: float = 1.2  # split a line into segments at gaps > 1.2 x font size
    use_image: bool = False  # the experiment found the page image unnecessary for gemma-4 (TB 14)
    replace_existing: bool = True
    max_pages: int = 60
    # cue first (2026-11-13, L-OPS-09): a side-by-side page is sent only if a ruling line or fill spans >= 60 % of
    # one of its side-by-side text bands within this vertical distance; the cue check after the call is unchanged
    cue_first: bool = True
    cue_band_tolerance_pt: float = 14.0


class Segment:
    __slots__ = ("id", "spans", "bbox", "text")

    def __init__(self, sid: str, spans: list[TextSpan]):
        self.id, self.spans = sid, spans
        self.bbox = BBox.union_all([s.bbox for s in spans])
        self.text = " ".join(s.text for s in spans)


def page_segments(ir: DocumentIR, pi: int, gap: float) -> list[Segment]:
    page = ir.pages[pi]
    spans = {s.id: s for s in page.spans}
    groups: list[list[TextSpan]] = []
    for line in page.lines:
        ss = sorted((spans[i] for i in line.span_ids if i in spans), key=lambda s: s.bbox.x0)
        cur: list[TextSpan] = []
        for s in ss:
            if cur and s.bbox.x0 - cur[-1].bbox.x1 > gap * max(s.font_size or 10.0, 6.0):
                groups.append(cur)
                cur = []
            cur.append(s)
        if cur:
            groups.append(cur)
    groups.sort(key=lambda g: (-g[0].bbox.y1, g[0].bbox.x0))
    return [Segment(f"s{k}", g) for k, g in enumerate(groups)]


def _bands(ir: DocumentIR, pi: int, gap: float) -> list[list[Segment]]:
    """Heights at which >= 2 text segments stand side by side (one layout line or several)."""
    bands: list[list[Segment]] = []
    for sg in sorted(page_segments(ir, pi, gap), key=lambda x: -x.bbox.cy):
        band = next((b for b in bands if abs(b[0].bbox.cy - sg.bbox.cy) <= 3.0), None)
        if band is None:
            bands.append([sg])
        else:
            band.append(sg)
    return [b for b in bands if len(b) >= 2]


def _band_has_cue(page, bands: list[list[Segment]], coverage: float, tol: float) -> bool:
    """A ruling line or fill that spans >= ``coverage`` of a side-by-side band's width, within ``tol`` points."""
    paths = [g.bbox for g in page.graphics if g.kind == GraphicKind.PATH and (g.is_line or g.is_rect or g.fill)]
    for band in bands:
        bb = BBox.union_all([s.bbox for s in band])
        for gb in paths:
            if min(gb.x1, bb.x1) - max(gb.x0, bb.x0) >= coverage * max(bb.width, 1.0) and \
                    gb.y1 >= bb.y0 - tol and gb.y0 <= bb.y1 + tol:
                return True
    return False


def _candidate_pages(ir: DocumentIR, gap: float, params: Optional["GenAITablesParams"] = None,
                     counts: Optional[dict] = None) -> list[int]:
    """Pages worth a call: an existing Table, a table caption, a scanned page with an OCR text layer (OCR lines
    rarely span several cells), or >= 3 heights at which >= 2 text segments stand side by side (whether the layout
    stage built one line or several there). With ``cue_first`` the last kind is sent only if a drawn cue lies at one
    of those heights: without one, any proposal would be rejected after the call anyway (L-OPS-09)."""
    out = []
    table_pages = {p for e in ir.elements.values() if e.role == Role.TABLE for p in _el_pages(ir, e)}
    for p in ir.pages:
        if p.index in table_pages or any(TABLE_CAPTION_RE.match(l.text or "") for l in p.lines) or \
                ((p.features.is_scanned or p.features.invisible_text_chars > 0) and len(p.lines) >= 4):
            out.append(p.index)
            continue
        bands = _bands(ir, p.index, gap)
        if len(bands) < 3:
            continue
        if params is not None and params.cue_first and \
                not _band_has_cue(p, bands, params.min_rule_coverage, params.cue_band_tolerance_pt):
            if counts is not None:
                counts["pages_skipped_no_cue"] = counts.get("pages_skipped_no_cue", 0) + 1
            continue
        out.append(p.index)
    return out


def _el_pages(ir: DocumentIR, el: Element) -> set[int]:
    pages = set(el.pages)
    for c in el.children:
        if c in ir.elements:
            pages |= _el_pages(ir, ir.elements[c])
    return pages


def _subtree(ir: DocumentIR, eid: str) -> list[Element]:
    out = []
    for c in ir.elements[eid].children:
        if c in ir.elements:
            out.append(ir.elements[c])
            out.extend(_subtree(ir, c))
    return out


def _place(rows: list[list[CellOut]]) -> list[tuple[int, int, CellOut]]:
    occupied, out = set(), []
    for r, row in enumerate(rows):
        c = 0
        for cell in row:
            while (r, c) in occupied:
                c += 1
            rs, cs = max(1, cell.rowspan), max(1, cell.colspan)
            for dr in range(rs):
                for dc in range(cs):
                    occupied.add((r + dr, c + dc))
            out.append((r, c, cell))
            c += cs
    return out


class GenAITables(StageAdapter):
    name = "genai_tables"
    stage = Stage.STRUCTURE
    version = "1.0"
    description = "LLM table structure on the page's text segments (ID-grounded), applied only behind drawn cues (D31)."
    requires = ("llm",)
    uses_genai = True
    deterministic = False
    Params = GenAITablesParams

    def run(self, ir: Optional[DocumentIR], ctx, params: GenAITablesParams) -> StageResult:  # type: ignore[override]
        from pdfa11y.adapters.ai.render import render_page_png
        from pdfa11y.adapters.ai.stage_adapters import _gateway, _prov, _usage
        assert ir is not None
        gw = _gateway(ctx)
        start = len(gw.ledger)
        counts: dict[str, int] = defaultdict(int)
        pages = _candidate_pages(ir, params.segment_gap, params, counts)[: params.max_pages]
        counts["candidate_pages"] = len(pages)
        # Requests are built from the page text and image only, which _apply never changes, so all of them are
        # prepared first, sent in parallel (PDFA11Y_AI_CONCURRENCY) and applied in page order (D45).
        prepared: list[tuple[int, list[Segment], AIRequest]] = []
        for pi in pages:
            segs = page_segments(ir, pi, params.segment_gap)
            if len(segs) < 4:
                continue
            page = ir.pages[pi]
            W, H = page.width or 1.0, page.height or 1.0
            lines = [f"{s.id} | [{round(s.bbox.x0 / W * 1000)}, {round((1 - s.bbox.y1 / H) * 1000)}, "
                     f"{round(s.bbox.x1 / W * 1000)}, {round((1 - s.bbox.y0 / H) * 1000)}] | {s.text[:120]}" for s in segs]
            images = [AIImage(render_page_png(ctx.working_pdf, pi, max_px=1400)[0], label="Page image:")] \
                if params.use_image else []
            req = AIRequest(purpose="table_structure", system=P.TABLES_SYSTEM, schema=P.TABLES_SCHEMA, images=images,
                            user_text=f"Page {pi + 1}. Text segments (id | box | text):\n" + P.fence("\n".join(lines)),
                            max_tokens=8000, prompt_version=P.TABLES_VERSION)
            prepared.append((pi, segs, req))
        if prepared:
            gw.provider("llm")  # resolve the provider once, before any thread uses it
        results = call_all(lambda r: gw.call("llm", r, PageTablesOut, stage="structure"),
                           [r for _, _, r in prepared], stop_on=(AIUnavailable, AIBudgetExceeded))
        for (pi, segs, req), res in zip(prepared, results):
            if isinstance(res, AIUnavailable):
                raise res
            if isinstance(res, AIBudgetExceeded):
                ir.add_issue("structure.genai_budget_reached", f"{res}; table structure stopped at page {pi + 1}",
                             Severity.WARNING, stage="structure", requirement_ids=["PER-13"])
                break
            if isinstance(res, NotSent):  # cannot precede a stop result; kept as a guard
                break
            if isinstance(res, AIError):
                counts["page_errors"] += 1
                ir.add_issue("structure.genai_tables_failed", f"page {pi + 1}: {res}", Severity.WARNING,
                             stage="structure", page=pi, requirement_ids=["PER-13"])
                continue
            if isinstance(res, BaseException):
                raise res
            out, resp = res
            counts["pages_sent"] += 1
            prov = _prov(self, "structure", req, resp)
            for t in out.tables:
                counts["proposals"] += 1
                outcome, reason = self._apply(ir, pi, segs, t, params, prov)
                counts[outcome] += 1
                ir.add_decision(stage="structure", rule=f"genai.table.{outcome}", outcome=outcome, reason=reason,
                                features={"page": pi, "rows": len(t.rows), "confidence": t.confidence})
        if counts.get("accepted") or counts.get("replaced"):
            resequence_content(ir)
            assign_reading_order(ir)
        status = StageStatus.OK if not counts.get("page_errors") else StageStatus.PARTIAL
        c = dict(counts)
        return StageResult(ir=ir, status=status, counts=c, usage=_usage(gw, start),
                           summary=", ".join(f"{k}={v}" for k, v in sorted(c.items())))

    # ------------------------------------------------------------------------------------------------------------
    owner_roles = OWNER_ROLES  # roles whose text may become table cells
    table_source = "genai"
    check_geometry = True

    @staticmethod
    def _normalise(rows: list[list[CellOut]], by_id: dict) -> tuple[list[list[CellOut]], Optional[str], int]:
        """D72: a segment repeated in the next cell of the same row is one cell spanning both columns (a header over
        two columns, "Energieverbrauchskennwert" on Mietvertrag.pdf p. 33, rejected the whole table before); a segment
        repeated elsewhere stays in its first cell. Unknown ids are dropped when they are at most 10 % of all ids."""
        ids = [i for row in rows for c in row for i in c.ids]
        unknown = [i for i in ids if i not in by_id]
        if ids and len(unknown) > 0.1 * len(ids):
            return rows, f"unknown or repeated segment ids {unknown[:3]}", 0
        fixed = 0
        used: set[str] = set()
        out: list[list[CellOut]] = []
        for row in rows:
            new_row: list[CellOut] = []
            for c in row:
                keep = [i for i in c.ids if i in by_id]
                if new_row and keep and set(keep) <= set(new_row[-1].ids):
                    new_row[-1] = new_row[-1].model_copy(update={"colspan": new_row[-1].colspan + max(1, c.colspan)})
                    fixed += 1
                    continue
                dup = [i for i in keep if i in used]
                fixed += len(dup) + (len(c.ids) - len(keep))
                keep = [i for i in keep if i not in used]
                used.update(keep)
                new_row.append(c.model_copy(update={"ids": keep}))
            out.append(new_row)
        return out, None, fixed

    def _apply(self, ir: DocumentIR, pi: int, segs: list[Segment], t: TableOut, params: GenAITablesParams, prov):
        by_id = {s.id: s for s in segs}
        rows, why, _ = self._normalise([r.cells for r in t.rows if r.cells], by_id)
        if why:
            return "rejected", why
        used: set[str] = {i for row in rows for c in row for i in c.ids}
        if not used:
            return "rejected", "no text in the proposed cells"
        placed = _place(rows)
        ncols = max((c + cell.colspan for _, c, cell in placed), default=0)
        if len(rows) < 2 or ncols < 2:
            return "rejected", "fewer than 2 rows or 2 columns"
        if t.confidence < params.min_confidence:
            return "rejected", f"confidence {t.confidence} < {params.min_confidence}"
        if not any(cell.ids and not cell.header for _, _, cell in placed):
            return "rejected", "no data cell (every cell marked as header)"
        bbox = BBox.union_all([by_id[i].bbox for i in used])
        # geometry: rows top to bottom, cells left to right (a model that predicts the cell grid itself, TableFormer,
        # skips this check: text running over several header cells would fail it)
        centers = [] if self.check_geometry else None
        for r, row in enumerate(rows if centers is not None else []):
            boxes = [BBox.union_all([by_id[i].bbox for i in c.ids]) for c in row if c.ids and c.rowspan <= 1]
            if boxes:
                centers.append(sum(b.cy for b in boxes) / len(boxes))
            for a, b in zip([x for x in boxes], boxes[1:]):
                if b.x0 < a.x1 - 2.0:
                    return "rejected", f"cells of row {r + 1} overlap or are not left to right"
        if centers and any(b > a + 1.0 for a, b in zip(centers, centers[1:])):
            return "rejected", "rows are not top to bottom"
        span_ids = {s.id for i in used for s in by_id[i].spans}
        owner: dict[str, Element] = {}
        for el in ir.elements.values():
            for ref in el.content:
                if ref.kind == "span" and ref.ref_id in span_ids:
                    owner[ref.ref_id] = el
        tables = {self._table_of(ir, el) for el in owner.values()}
        tables.discard(None)
        if tables:  # existing table: restructure only
            if len(tables) > 1 or any(el.role not in (Role.TH, Role.TD) for el in owner.values()):
                return "rejected", "overlaps an existing table only partly"
            if not params.replace_existing:
                return "rejected", "existing table (replace_existing off)"
            return self._replace(ir, ir.elements[tables.pop()], rows, placed, by_id, span_ids, prov)
        bad = {el.role.value for el in owner.values() if el.role not in self.owner_roles}
        if bad or len(owner) < len(span_ids):
            return "rejected", f"text belongs to {sorted(bad) or 'no element'}"
        cue = self._cue(ir, pi, bbox, params)
        if cue is None:
            return "rejected", "no drawn cue (ruling line, fill, table caption or scanned image)"
        self._create(ir, pi, rows, placed, by_id, owner, bbox, cue, t.confidence, prov)
        return "accepted", f"{len(rows)}x{ncols} table, cue: {cue}"

    @staticmethod
    def _table_of(ir: DocumentIR, el: Element) -> Optional[str]:
        cur = el
        while cur is not None:
            if cur.role == Role.TABLE:
                return cur.id
            cur = ir.elements.get(cur.parent_id) if cur.parent_id else None
        return None

    def _cue(self, ir: DocumentIR, pi: int, bbox: BBox, params: GenAITablesParams) -> Optional[str]:
        page = ir.pages[pi]
        width = max(bbox.width, 1.0)
        for g in page.graphics:
            gb = g.bbox
            if g.kind == GraphicKind.PATH and (g.is_line or g.is_rect or g.fill):
                overlap = min(gb.x1, bbox.x1) - max(gb.x0, bbox.x0)
                if overlap >= params.min_rule_coverage * width and gb.y1 >= bbox.y0 - 6 and gb.y0 <= bbox.y1 + 6:
                    return "ruling or fill"
            if g.kind in (GraphicKind.IMAGE, GraphicKind.INLINE_IMAGE) and bbox.area > 0 and \
                    bbox.intersection_area(gb) >= 0.9 * bbox.area:
                return "raster image (scanned)"
        for line in page.lines:
            lb = line.bbox
            near = (0 <= lb.y0 - bbox.y1 <= params.caption_distance_pt) or (0 <= bbox.y0 - lb.y1 <= params.caption_distance_pt)
            if near and TABLE_CAPTION_RE.match(line.text or "") and lb.x0 < bbox.x1 and lb.x1 > bbox.x0:
                return "table caption"
        return None

    # ------------------------------------------------------------------------------------------------------------
    def _new_id(self, ir: DocumentIR) -> str:
        n = len(ir.elements)
        while f"gt{n}" in ir.elements:
            n += 1
        return f"gt{n}"

    def _new(self, ir: DocumentIR, role: Role, parent: Element, index: Optional[int] = None, **kw) -> Element:
        el = Element(id=self._new_id(ir), role=role, parent_id=parent.id, source_adapter=self.name, **kw)
        ir.elements[el.id] = el
        if index is None:
            parent.children.append(el.id)
        else:
            parent.children.insert(index, el.id)
        return el

    def _cells(self, ir: DocumentIR, tbl: Element, pi: int, rows, placed, by_id, prov) -> None:
        spans = ir.span_index()
        header_rows = {r for r, row in enumerate(rows) if row and all(c.header for c in row)}
        trs = [self._new(ir, Role.TR, tbl, provenance=[prov]) for _ in rows]
        col_head: dict[int, list[str]] = defaultdict(list)
        row_head: dict[int, list[str]] = defaultdict(list)
        cells = []
        for r, c, cell in placed:
            is_h = bool(cell.header)
            scope = ("Column" if r in header_rows else "Row") if is_h else None
            el = self._new(ir, Role.TH if is_h else Role.TD, trs[r], provenance=[prov], pages=[pi],
                           table_cell=TableCellInfo(row=r, col=c, row_span=max(1, cell.rowspan),
                                                    col_span=max(1, cell.colspan), is_header=is_h, scope=scope))
            ss = [s for i in cell.ids for s in by_id[i].spans]
            el.content = [ContentRef(kind="span", ref_id=s.id, page=s.page, seq=10**7 + k) for k, s in enumerate(ss)]
            el.text = _join([spans[s.id] for s in ss]) if ss else ""
            if ss:
                el.bbox = BBox.union_all([s.bbox for s in ss])
            cells.append((r, c, cell, el))
            if is_h:
                for dc in range(max(1, cell.colspan)):
                    if scope == "Column":
                        col_head[c + dc].append(el.id)
                for dr in range(max(1, cell.rowspan)):
                    if scope == "Row":
                        row_head[r + dr].append(el.id)
        for r, c, cell, el in cells:
            if not cell.header:
                el.table_cell.header_ids = list(dict.fromkeys(
                    [h for dc in range(max(1, cell.colspan)) for h in col_head.get(c + dc, [])] + row_head.get(r, [])))

    def _create(self, ir, pi, rows, placed, by_id, owner, bbox, cue, conf, prov) -> None:
        affected = sorted({id(e): e for e in owner.values()}.values(),
                          key=lambda e: (e.reading_order if e.reading_order is not None else 10**9))
        block = affected[0]
        while block.role in LIST_ROLES and block.parent_id and ir.elements[block.parent_id].role in LIST_ROLES | {Role.L}:
            block = ir.elements[block.parent_id]
        parent = ir.elements[block.parent_id]
        index = parent.children.index(block.id)
        ncols = max(c + cell.colspan for _, c, cell in placed)
        tbl = self._new(ir, Role.TABLE, parent, index, table_shape=(len(rows), ncols), confidence=0.8, bbox=bbox,
                        pages=[pi], provenance=[prov], attributes={"table_source": self.table_source},
                        evidence=[Evidence(kind=f"{self.table_source}_table_structure",
                                           detail=f"cue: {cue}; confidence {conf}")])
        taken = {s.id for i in {x for row in rows for c in row for x in c.ids} for s in by_id[i].spans}
        spans = ir.span_index()
        for el in affected:
            el.content = [r for r in el.content if not (r.kind == "span" and r.ref_id in taken)]
            el.text = _join([spans[r.ref_id] for r in el.content if r.kind == "span" and r.ref_id in spans])
        self._cells(ir, tbl, pi, rows, placed, by_id, prov)
        self._drop_empty(ir, affected, self.owner_roles)
        # a "Table N" paragraph right before the table becomes its caption
        sib = parent.children
        k = sib.index(tbl.id)
        prev = ir.elements.get(sib[k - 1]) if k > 0 else None
        if prev is not None and prev.role in (Role.P, Role.CAPTION) and not prev.caption_for and not prev.children \
                and TABLE_CAPTION_RE.match(prev.text or "") and len(prev.text) < 300:
            sib.remove(prev.id)
            prev.role, prev.parent_id, prev.caption_for = Role.CAPTION, tbl.id, tbl.id
            tbl.children.insert(0, prev.id)
            tbl.caption_id = prev.id

    def _replace(self, ir, tbl: Element, rows, placed, by_id, span_ids, prov):
        old_cells = [e for e in _subtree(ir, tbl.id) if e.role in (Role.TH, Role.TD)]
        old_spans = {r.ref_id for e in old_cells for r in e.content if r.kind == "span"}
        old_rows = [e for e in _subtree(ir, tbl.id) if e.role == Role.TR]
        if old_spans != span_ids:
            return "rejected", "proposal does not cover exactly the text of the existing table"
        if len(old_rows) != len(rows):
            return "rejected", f"existing table has {len(old_rows)} rows, proposal {len(rows)}"
        old_head = set()
        for e in old_cells:
            tc = e.table_cell
            if tc is not None and e.role == Role.TH:
                old_head |= {(tc.row + dr, tc.col + dc) for dr in range(tc.row_span) for dc in range(tc.col_span)}
        r0 = min((e.table_cell.row for e in old_cells if e.table_cell), default=0)
        old_head = {(r - r0, c) for r, c in old_head}
        new_head = {(r + dr, c + dc) for r, c, cell in placed if cell.header
                    for dr in range(max(1, cell.rowspan)) for dc in range(max(1, cell.colspan))}
        if not old_head <= new_head:
            return "rejected", "proposal drops header cells of the existing table"
        old_shape = {(e.table_cell.row - r0, e.table_cell.col, e.table_cell.row_span, e.table_cell.col_span, e.role)
                     for e in old_cells if e.table_cell}
        new_shape = {(r, c, max(1, cell.rowspan), max(1, cell.colspan), Role.TH if cell.header else Role.TD)
                     for r, c, cell in placed}
        if old_shape == new_shape:
            return "confirmed", "proposal equals the existing table"
        for e in old_rows + old_cells:
            ir.elements.pop(e.id, None)
        tbl.children = [c for c in tbl.children if c in ir.elements]
        pi = next(iter(tbl.pages), None)
        if pi is None:
            pi = next((r.page for e in old_cells for r in e.content), 0)
        self._cells(ir, tbl, pi, rows, placed, by_id, prov)
        tbl.table_shape = (len(rows), max(c + cell.colspan for _, c, cell in placed))
        tbl.provenance.append(prov)
        tbl.evidence.append(Evidence(kind="genai_table_structure", detail="header cells and merged cells revised"))
        return "replaced", "same text and rows; header cells and merged cells revised"

    @staticmethod
    def _drop_empty(ir: DocumentIR, affected: list[Element], roles: set = OWNER_ROLES) -> None:
        todo = list(affected)
        while todo:
            el = todo.pop()
            if el.id not in ir.elements or el.content or el.children or el.role not in set(roles) | {Role.L}:
                continue
            ir.elements.pop(el.id)
            parent = ir.elements.get(el.parent_id) if el.parent_id else None
            if parent is not None:
                parent.children = [c for c in parent.children if c != el.id]
                todo.append(parent)
