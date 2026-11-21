"""Stage 2 - Layout extraction: grounded spans, lines, graphics and regions."""

from __future__ import annotations

import re
from collections import defaultdict
from statistics import median
from typing import Optional

from pdfa11y.adapters.layout.grounded import GlyphRec, GraphicRec, iter_page_primitives
from pdfa11y.adapters.layout.xycut import Box, CutStats, column_count, xycut
from pdfa11y.ir.models import (
    BBox, ContentRef, DocumentIR, GraphicKind, GraphicObject, Line, PageIR, Region, Severity, TextSpan,
)
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

BOLD_RE = re.compile(r"(bold|black|heavy|semibold|demi|extrabold|ultrabold|\bbd\b|-bd|,bold)", re.I)
ITALIC_RE = re.compile(r"(italic|oblique|-it\b|\bit$|,italic|slanted)", re.I)
BULLET_CHARS = set("•◦▪▫‣⁃●○■□–—∙·*")


def nbox(b: BBox, w: float, h: float) -> BBox:
    return BBox(x0=round(b.x0 / w, 5), y0=round(1 - b.y1 / h, 5), x1=round(b.x1 / w, 5), y1=round(1 - b.y0 / h, 5))


class LayoutParams(AdapterParams):
    word_gap_em: float = 0.18  # glyph gap (in font-size units) that starts a new word span
    col_gap_em: float = 1.2  # minimum gutter width (em) for a vertical XY-cut
    # D53: narrower gutters (from this width) count only between two wide text columns with >= 4 rows side by side;
    # 0 = off (L-LAY-01)
    narrow_col_gap_em: float = 0.6
    line_overlap: float = 0.5  # vertical overlap ratio for spans on the same line
    include_invisible_text: bool = True  # OCR text layers (render mode 3) are real content


class PdfminerGroundedLayout(StageAdapter):
    name = "pdfminer_grounded"
    stage = Stage.LAYOUT
    version = "1.0"
    description = "pdfminer.six glyph geometry driven by pikepdf operators; XY-cut regions/columns."
    Params = LayoutParams

    def run(self, ir: Optional[DocumentIR], ctx, params: LayoutParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        total_spans = 0
        mismatched = 0
        unrotated = _perpendicular_pages(ctx.working_pdf, ir)
        for pi in sorted(unrotated):
            ir.add_decision(stage="layout", rule="layout.unrotated_space", outcome=f"page {pi}",
                            reason="most glyphs are not upright in the displayed (rotated) page; layout is analysed in "
                                   "unrotated user space where the text runs horizontally")
        for prims in iter_page_primitives(ctx.working_pdf, unrotated=unrotated):
            page = ir.pages[prims.index]
            if page.content_digest and page.content_digest != prims.content_digest:
                mismatched += 1
            page.content_digest = prims.content_digest
            page.content_op_count = prims.op_count
            page.layout_rotation = prims.rotation
            page.width, page.height = prims.width, prims.height
            if prims.index in unrotated:
                for a in page.annotations:
                    if a.rect_user is not None:
                        mb = page.mediabox
                        a.rect = BBox(x0=a.rect_user.x0 - mb[0], y0=a.rect_user.y0 - mb[1],
                                      x1=a.rect_user.x1 - mb[0], y1=a.rect_user.y1 - mb[1])
            page.spans = _build_spans(prims.index, prims.glyphs, page, params)
            page.graphics = _build_graphics(prims.index, prims.graphics, page)
            _build_lines_regions(page, params)
            total_spans += len(page.spans)
            for w in prims.warnings[:20]:
                ir.add_issue("layout.content_warning", w, Severity.INFO, stage="layout", page=prims.index)
            unmapped = sum(1 for s in page.spans if not s.unicode_ok)
            if unmapped:
                ir.add_issue("layout.unmapped_unicode", f"{unmapped} spans contain glyphs without Unicode mapping",
                             Severity.WARNING, stage="layout", page=prims.index, requirement_ids=["PER-19"])
        if mismatched:
            ir.add_issue("layout.digest_changed", f"{mismatched} pages changed since parsing (working PDF replaced)",
                         Severity.INFO, stage="layout")
        _ground_original_structure(ir)
        ir.profile.multi_column_pages = sum(1 for p in ir.pages if p.features.column_count > 1)
        return StageResult(ir=ir, status=StageStatus.OK,
                           summary=f"{total_spans} spans, {sum(len(p.lines) for p in ir.pages)} lines, "
                                   f"{sum(len(p.graphics) for p in ir.pages)} graphics",
                           counts={"spans": total_spans, "lines": sum(len(p.lines) for p in ir.pages),
                                   "graphics": sum(len(p.graphics) for p in ir.pages)})


def _perpendicular_pages(pdf, ir: DocumentIR) -> set[int]:
    rotated = {p.index for p in ir.pages if p.rotation in (90, 270)}
    if not rotated:
        return set()
    out = set()
    for prims in iter_page_primitives(pdf, pages=rotated):
        g = [x for x in prims.glyphs if x.text.strip()]
        if g and sum(1 for x in g if x.upright) / len(g) < 0.5:
            out.add(prims.index)
    return out


def _build_spans(pi: int, glyphs: list[GlyphRec], page: PageIR, params: LayoutParams) -> list[TextSpan]:
    by_op: dict[int, list[GlyphRec]] = defaultdict(list)
    for g in glyphs:
        if g.render_mode == 3 and not params.include_invisible_text:
            continue
        by_op[g.op_index].append(g)
    spans: list[TextSpan] = []
    for op in sorted(by_op):
        gs = by_op[op]
        cur: list[GlyphRec] = []

        lead_space = [False]  # a whitespace glyph came before the next run of this operator

        def flush(space_after: bool, char: bool = False) -> None:
            if not cur:
                if char:
                    lead_space[0] = True
                return
            text = "".join(g.text for g in cur)
            x0 = min(g.bbox[0] for g in cur); y0 = min(g.bbox[1] for g in cur)
            x1 = max(g.bbox[2] for g in cur); y1 = max(g.bbox[3] for g in cur)
            b = BBox(x0=round(x0, 2), y0=round(y0, 2), x1=round(x1, 2), y1=round(y1, 2))
            f = cur[0]
            in_form = f.in_form
            cs = 0 if in_form else cur[0].char_index
            ce = 1 if in_form else cur[-1].char_index + 1
            spans.append(TextSpan(
                id=f"p{pi}-s{len(spans)}", page=pi, op_index=op, char_start=cs, char_end=ce, text=text,
                bbox=b, nbox=nbox(b, page.width, page.height), font_name=f.fontname,
                font_size=round(median(g.size for g in cur), 2),
                bold=bool(BOLD_RE.search(f.fontname)) or f.render_mode == 2,
                italic=bool(ITALIC_RE.search(f.fontname)), color=f.color, splittable=not in_form,
                in_form_xobject=in_form, existing_mcid=f.existing_mcid, invisible=f.render_mode == 3,
                unicode_ok=not any(g.text.startswith("(cid:") for g in cur), space_after=space_after,
                space_char_after=char, space_char_before=lead_space[0],
                source_artifact=all(g.in_artifact for g in cur),
            ))
            cur.clear()
            lead_space[0] = False

        prev: Optional[GlyphRec] = None
        for g in gs:
            if not g.text or g.text.isspace():
                flush(True, char=bool(g.text))
                prev = None
                continue
            if prev is not None and not g.in_form:
                gap = g.bbox[0] - prev.bbox[2]
                size = max(prev.size, 1.0)
                same_line = abs(g.bbox[1] - prev.bbox[1]) < 0.5 * size
                if not same_line or gap > params.word_gap_em * size or gap < -2 * size:
                    flush(gap > 0 and same_line)
            elif prev is not None and g.in_form:
                gap = g.bbox[0] - prev.bbox[2]
                if abs(g.bbox[1] - prev.bbox[1]) > 0.5 * max(prev.size, 1) or gap > params.word_gap_em * max(prev.size, 1):
                    flush(True)
            # split a leading bullet glued to the word ("•Item")
            if cur and len(cur) == 1 and cur[0].text in BULLET_CHARS and g.text not in BULLET_CHARS:
                flush(False)
            cur.append(g)
            prev = g
        flush(False)
    return spans


def _build_graphics(pi: int, recs: list[GraphicRec], page: PageIR) -> list[GraphicObject]:
    units: dict[tuple, list[GraphicRec]] = {}
    for r in recs:
        key = (r.op_start, r.op_end, "img" if r.kind in ("image", "inline_image") else r.kind,
               r.digest if r.kind in ("image", "inline_image") else None)
        units.setdefault(key, []).append(r)
    out: list[GraphicObject] = []
    for (s, e, _k, _d), rs in sorted(units.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        r0 = rs[0]
        b = BBox(x0=round(min(r.bbox[0] for r in rs), 2), y0=round(min(r.bbox[1] for r in rs), 2),
                 x1=round(max(r.bbox[2] for r in rs), 2), y1=round(max(r.bbox[3] for r in rs), 2))
        kind = GraphicKind(r0.kind)
        out.append(GraphicObject(
            id=f"p{pi}-g{len(out)}", page=pi, kind=kind, op_start=s, op_end=e, bbox=b,
            nbox=nbox(b, page.width, page.height), xobject_name=r0.name, image_width=r0.width,
            image_height=r0.height, image_digest=r0.digest, stroke=any(r.stroke for r in rs),
            fill=any(r.fill for r in rs), is_line=all(r.is_line for r in rs) or _thin(b),
            is_rect=len(rs) == 1 and r0.is_rect, existing_mcid=r0.existing_mcid,
        ))
    return out


def _thin(b: BBox) -> bool:
    return (b.height <= 1.5 and b.width > 5) or (b.width <= 1.5 and b.height > 5)


def _build_lines_regions(page: PageIR, params: LayoutParams) -> None:
    spans = [s for s in page.spans]
    if not spans:
        page.lines, page.regions = [], []
        return
    boxes = [Box(s.bbox.x0, s.bbox.y0, s.bbox.x1, s.bbox.y1, max(s.font_size, 1.0), s) for s in spans]
    stats = CutStats()
    leaves = xycut(boxes, col_gap_em=params.col_gap_em, stats=stats, narrow_gap_em=params.narrow_col_gap_em)
    em = median(s.font_size for s in spans) or 10.0
    page.features.column_count = column_count(leaves, page.height, em)
    lines: list[Line] = []
    regions: list[Region] = []
    for li, leaf in enumerate(leaves):
        rid = f"p{page.index}-r{li}"
        rb = BBox(x0=min(b.x0 for b in leaf), y0=min(b.y0 for b in leaf), x1=max(b.x1 for b in leaf), y1=max(b.y1 for b in leaf))
        regions.append(Region(id=rid, page=page.index, kind="block", bbox=rb, order=li))
        for group in _group_lines([b.item for b in leaf], params.line_overlap):
            group.sort(key=lambda s: s.bbox.x0)
            b = BBox.union_all([s.bbox for s in group])
            assert b is not None
            text = _join_text(group)
            nchar = sum(len(s.text) for s in group) or 1
            lines.append(Line(
                id=f"p{page.index}-l{len(lines)}", page=page.index, span_ids=[s.id for s in group], bbox=b,
                text=text, font_size=round(median(s.font_size for s in group), 2),
                bold_ratio=round(sum(len(s.text) for s in group if s.bold) / nchar, 3), region_id=rid,
            ))
    page.lines = lines
    page.regions = regions


def _group_lines(spans: list[TextSpan], overlap: float) -> list[list[TextSpan]]:
    spans = sorted(spans, key=lambda s: (-s.bbox.cy, s.bbox.x0))
    groups: list[list[TextSpan]] = []
    for s in spans:
        placed = False
        for g in reversed(groups[-3:]):
            ref_y0 = min(x.bbox.y0 for x in g); ref_y1 = max(x.bbox.y1 for x in g)
            ov = min(ref_y1, s.bbox.y1) - max(ref_y0, s.bbox.y0)
            if ov >= overlap * min(s.bbox.height, ref_y1 - ref_y0, max(s.font_size, 1)):
                g.append(s)
                placed = True
                break
        if not placed:
            groups.append([s])
    return groups


def _join_text(spans: list[TextSpan]) -> str:
    out = []
    for i, s in enumerate(spans):
        out.append(s.text)
        if i + 1 < len(spans):
            nxt = spans[i + 1]
            gap = nxt.bbox.x0 - s.bbox.x1
            if s.space_after or gap > 0.12 * max(s.font_size, 1):
                out.append(" ")
    return "".join(out)


def _ground_original_structure(ir: DocumentIR) -> None:
    """Attach span/graphic references to elements of the pre-existing structure tree."""
    if not ir.original_elements:
        return
    by_mcid: dict[tuple[int, int], list[ContentRef]] = defaultdict(list)
    seq = 0
    for p in ir.pages:
        for s in p.spans:
            if s.existing_mcid is not None:
                by_mcid[(p.index, s.existing_mcid)].append(ContentRef(kind="span", ref_id=s.id, page=p.index, seq=seq))
                seq += 1
        for g in p.graphics:
            if g.existing_mcid is not None:
                by_mcid[(p.index, g.existing_mcid)].append(ContentRef(kind="graphic", ref_id=g.id, page=p.index, seq=seq))
                seq += 1
    spans = ir.span_index()
    for el in ir.original_elements.values():
        refs: list[ContentRef] = []
        for pg, mcid in el.attributes.get("mcids", []):
            if pg is None:
                continue
            refs.extend(by_mcid.get((pg, mcid), []))
        el.content = refs
        texts = [spans[r.ref_id].text for r in refs if r.kind == "span" and r.ref_id in spans]
        el.text = " ".join(texts)[:2000]
        boxes = [spans[r.ref_id].bbox for r in refs if r.kind == "span" and r.ref_id in spans]
        el.bbox = BBox.union_all(boxes)
