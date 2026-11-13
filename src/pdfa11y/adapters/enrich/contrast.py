"""Text contrast repair (D34): text whose colour fails WCAG 1.4.3 against a uniform background gets a darker (or
lighter) colour of the same hue, just enough to pass.

This is the one place where pdfa11y changes how a page looks. It is deterministic and conservative:

* Only visible text in the page content stream (not invisible OCR text, not text in form XObjects) whose colour is
  given in a device colour space (gray, RGB or CMYK: 1, 3 or 4 components).
* The background is the dominant colour of the rendered region under the text (box plus 2 pt); it must cover
  >= ``min_uniform_share`` of the region, otherwise (photo, gradient, pattern) the text is left alone.
* Required ratio as in WCAG 2.2: 4.5:1, or 3:1 for large text (>= 18 pt, or bold >= 14 pt). The new colour mixes
  the old one towards black (light background) or white (dark background) with the smallest share that reaches the
  required ratio plus ``margin``; hue and the rest of the page stay as they are.
* The stage only records the new colour on the spans (``TextSpan.fill_override``); the writer sets it before the
  text-showing operator and restores the original colour after it (content_tagger.tag_page). Pages whose content
  uses colour-space operators (cs/sc/scn) are skipped by the writer, because restoring with a device operator would
  change the current colour space.
"""

from __future__ import annotations

import io
from collections import Counter, defaultdict
from typing import Optional

from pdfa11y.ir.models import DocumentIR, Severity, TextSpan
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus


class ContrastParams(AdapterParams):
    normal_ratio: float = 4.5
    large_ratio: float = 3.0
    large_pt: float = 18.0
    large_bold_pt: float = 14.0
    margin: float = 0.3  # aim a little above the threshold (rounding, anti-aliasing)
    min_uniform_share: float = 0.6
    render_px: int = 1800
    pad_pt: float = 2.0


def parse_color(s: Optional[str]) -> Optional[tuple[float, ...]]:
    if not s:
        return None
    try:
        vals = tuple(float(x) for x in str(s).split(","))
    except ValueError:
        return None
    return vals if len(vals) in (1, 3, 4) and all(0.0 <= v <= 1.0 for v in vals) else None


def to_rgb(c: tuple[float, ...]) -> tuple[float, float, float]:
    if len(c) == 1:
        return (c[0], c[0], c[0])
    if len(c) == 3:
        return c  # type: ignore[return-value]
    cy, m, y, k = c
    return ((1 - cy) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))


def luminance(rgb: tuple[float, float, float]) -> float:
    def ch(v: float) -> float:
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def repaired(fg: tuple[float, float, float], bg: tuple[float, float, float], need: float) -> Optional[tuple[float, float, float]]:
    """Smallest mix of ``fg`` away from ``bg`` (darker text stays darker, lighter text lighter) that reaches ``need``;
    None if impossible in that direction - the text is then left as it is rather than turned from light to dark."""
    target = (0.0, 0.0, 0.0) if luminance(fg) <= luminance(bg) else (1.0, 1.0, 1.0)

    def mix(t: float) -> tuple[float, float, float]:
        return tuple(f + (g - f) * t for f, g in zip(fg, target))  # type: ignore[return-value]
    if ratio(mix(1.0), bg) < need:
        return None
    lo, hi = 0.0, 1.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if ratio(mix(mid), bg) >= need:
            hi = mid
        else:
            lo = mid
    t = hi
    while t <= 1.0:  # rounding to 4 decimals must not fall below the target
        out = tuple(round(v, 4) for v in mix(t))
        if ratio(out, bg) >= need:  # type: ignore[arg-type]
            return out  # type: ignore[return-value]
        t = min(1.0, t + 0.002) if t < 1.0 else 1.1
    return None


def background(img, box_px: tuple[int, int, int, int], min_share: float) -> Optional[tuple[float, float, float]]:
    """Dominant colour of the region if it covers >= min_share of it (colours quantised to 16 levels)."""
    region = img.crop(box_px).convert("RGB")
    n = region.width * region.height
    if n < 16:
        return None
    q = Counter((r >> 4, g >> 4, b >> 4) for r, g, b in region.getdata())
    (key, cnt), = q.most_common(1)
    if cnt / n < min_share:
        return None
    pix = [p for p in region.getdata() if (p[0] >> 4, p[1] >> 4, p[2] >> 4) == key]
    return tuple(sum(p[i] for p in pix) / len(pix) / 255.0 for i in range(3))  # type: ignore[return-value]


class ContrastRepair(StageAdapter):
    name = "contrast_repair"
    stage = Stage.ENRICH
    version = "1.0"
    description = "Darker/lighter colour for text below the WCAG contrast ratio on a uniform background (D34)."
    deterministic = True
    Params = ContrastParams

    def run(self, ir: Optional[DocumentIR], ctx, params: ContrastParams) -> StageResult:  # type: ignore[override]
        from PIL import Image

        from pdfa11y.adapters.ai.render import render_page_png
        assert ir is not None
        counts: dict[str, int] = defaultdict(int)
        for page in ir.pages:
            groups: dict[tuple, list[TextSpan]] = defaultdict(list)
            for s in page.spans:
                c = parse_color(s.color)
                if c is None or s.invisible or s.in_form_xobject or not s.text.strip():
                    continue
                groups[(s.op_index, s.color, round(s.font_size or 0, 1), bool(s.bold))].append(s)
            if not groups:
                continue
            png, w, h = render_page_png(ctx.working_pdf, page.index, max_px=params.render_px)
            img = Image.open(io.BytesIO(png))
            sx, sy = img.width / page.width, img.height / page.height
            changed_page = 0
            for (_, color, size, bold), spans in groups.items():
                fg = to_rgb(parse_color(color))  # type: ignore[arg-type]
                x0 = min(s.bbox.x0 for s in spans) - params.pad_pt
                x1 = max(s.bbox.x1 for s in spans) + params.pad_pt
                y0 = min(s.bbox.y0 for s in spans) - params.pad_pt
                y1 = max(s.bbox.y1 for s in spans) + params.pad_pt
                box = (max(0, int(x0 * sx)), max(0, int((page.height - y1) * sy)),
                       min(img.width, int(x1 * sx) + 1), min(img.height, int((page.height - y0) * sy) + 1))
                if box[2] <= box[0] or box[3] <= box[1]:
                    continue
                bg = background(img, box, params.min_uniform_share)
                if bg is None:
                    counts["skipped_nonuniform_background"] += 1
                    continue
                large = size >= params.large_pt or (bold and size >= params.large_bold_pt)
                need = params.large_ratio if large else params.normal_ratio
                r0 = ratio(fg, bg)
                if r0 >= need:
                    continue
                new = repaired(fg, bg, need + params.margin)
                if new is None:
                    counts["not_repairable"] += 1
                    continue
                for s in spans:
                    s.fill_override = ",".join(f"{v:.4f}" for v in new)
                counts["text_groups_repaired"] += 1
                changed_page += 1
                ir.add_decision(stage="enrich", rule="contrast.repair", outcome=s.fill_override,
                                reason=f"{r0:.2f}:1 < {need}:1 on background "
                                       f"{','.join(f'{v:.3f}' for v in bg)}; new ratio {ratio(new, bg):.2f}:1",
                                features={"page": page.index, "op_index": spans[0].op_index, "text": " ".join(
                                    s.text for s in spans)[:60], "old": color})
            if changed_page:
                counts["pages_changed"] += 1
        if counts.get("text_groups_repaired"):
            ir.add_issue("enrich.contrast_repaired", f"{counts['text_groups_repaired']} text runs got a darker/lighter "
                         "colour for WCAG 1.4.3 (the page looks different there)", Severity.INFO, stage="enrich",
                         requirement_ids=["PER-18"])
        if counts.get("not_repairable"):
            ir.add_issue("enrich.contrast_not_repairable", f"{counts['not_repairable']} text runs stay below the WCAG "
                         "contrast ratio: the colour cannot move further away from the background (e.g. white text on "
                         "a mid-tone fill); only a darker background or dark text would pass", Severity.WARNING,
                         stage="enrich", requirement_ids=["PER-18"])
        c = dict(counts)
        return StageResult(ir=ir, status=StageStatus.OK, counts=c,
                           summary=", ".join(f"{k}={v}" for k, v in sorted(c.items())) or "no low-contrast text")
