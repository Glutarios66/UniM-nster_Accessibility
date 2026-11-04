"""Recursive XY-cut segmentation with column-gutter preference.

Classic XY-cut cuts at the widest whitespace gap.  For multi-column pages,
cutting horizontally first at inter-line gaps (which line up across columns)
would interleave columns, so a sufficiently wide *vertical* gutter is
preferred over horizontal cuts.  The result is an ordered list of leaves
(top-to-bottom, left-to-right), which defines the base reading order.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median
from typing import Generic, Optional, Sequence, TypeVar

T = TypeVar("T")


@dataclass
class Box(Generic[T]):
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    item: T


@dataclass
class CutStats:
    max_columns: int = 1
    vertical_cuts: int = 0
    horizontal_cuts: int = 0
    column_bands: list[tuple[float, float, int]] = field(default_factory=list)


def _gaps(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Return whitespace gaps (start, end) between merged intervals."""
    if not intervals:
        return []
    iv = sorted(intervals)
    gaps = []
    cur_end = iv[0][1]
    for s, e in iv[1:]:
        if s > cur_end:
            gaps.append((cur_end, s))
        cur_end = max(cur_end, e)
    return gaps


def xycut(boxes: Sequence[Box[T]], col_gap_em: float = 1.2, min_hgap_em: float = 0.15,
          stats: Optional[CutStats] = None, depth: int = 0) -> list[list[Box[T]]]:
    stats = stats if stats is not None else CutStats()
    if len(boxes) <= 1 or depth > 400:
        return [list(boxes)] if boxes else []
    em = median(b.size for b in boxes) or 10.0
    ymin, ymax = min(b.y0 for b in boxes), max(b.y1 for b in boxes)
    height = max(ymax - ymin, 1e-6)

    # vertical candidate: widest x-gap
    vgaps = _gaps([(b.x0, b.x1) for b in boxes])
    best_v = max(vgaps, key=lambda g: g[1] - g[0], default=None)
    v_ok = False
    if best_v is not None and best_v[1] - best_v[0] >= col_gap_em * em:
        cut = (best_v[0] + best_v[1]) / 2
        left = [b for b in boxes if b.x1 <= cut]
        right = [b for b in boxes if b.x0 >= cut]
        if left and right:
            lh = max(b.y1 for b in left) - min(b.y0 for b in left)
            rh = max(b.y1 for b in right) - min(b.y0 for b in right)
            lw = max(b.x1 for b in left) - min(b.x0 for b in left)
            rw = max(b.x1 for b in right) - min(b.x0 for b in right)
            # a gutter is a column separator if both sides have substantial height,
            # or the region is a single text band (e.g. "Title     Page 3")
            single_band = height <= 2.0 * em
            # a narrow side (list bullets, line numbers) is not a text column
            wide_enough = min(lw, rw) >= 3.0 * em
            v_ok = wide_enough and (single_band or (lh >= 0.25 * height and rh >= 0.25 * height))
    if v_ok:
        stats.vertical_cuts += 1
        cut = (best_v[0] + best_v[1]) / 2
        left = [b for b in boxes if b.x1 <= cut]
        right = [b for b in boxes if b.x0 >= cut]
        if height > 4 * em:
            # count columns at this level (left part may itself be split again)
            stats.column_bands.append((ymin, ymax, 2))
        return xycut(left, col_gap_em, min_hgap_em, stats, depth + 1) + xycut(right, col_gap_em, min_hgap_em, stats, depth + 1)

    hgaps = _gaps([(b.y0, b.y1) for b in boxes])
    best_h = max(hgaps, key=lambda g: g[1] - g[0], default=None)
    if best_h is not None and best_h[1] - best_h[0] >= min_hgap_em * em:
        stats.horizontal_cuts += 1
        cut = (best_h[0] + best_h[1]) / 2
        top = [b for b in boxes if b.y0 >= cut]
        bottom = [b for b in boxes if b.y1 <= cut]
        return xycut(top, col_gap_em, min_hgap_em, stats, depth + 1) + xycut(bottom, col_gap_em, min_hgap_em, stats, depth + 1)
    return [list(boxes)]


def column_count(leaves: list[list[Box[T]]], page_height: float, em: float) -> int:
    """Estimate the max number of side-by-side text columns of substantial height."""
    cols: list[tuple[float, float, float, float]] = []
    for leaf in leaves:
        if not leaf:
            continue
        cols.append((min(b.x0 for b in leaf), max(b.x1 for b in leaf), min(b.y0 for b in leaf), max(b.y1 for b in leaf)))
    if not cols:
        return 1
    text_x0 = min(c[0] for c in cols)
    text_x1 = max(c[1] for c in cols)
    full = 0.55 * (text_x1 - text_x0)
    cols = [c for c in cols if c[1] - c[0] <= full]  # full-width items (titles, figures) are not columns
    # merge leaves into vertical stripes by x-overlap
    stripes: list[list[float]] = []  # [x0, x1, total_height]
    for x0, x1, y0, y1 in sorted(cols):
        for s in stripes:
            ov = min(s[1], x1) - max(s[0], x0)
            if ov > 0.5 * min(s[1] - s[0], x1 - x0):
                s[0], s[1] = min(s[0], x0), max(s[1], x1)
                s[2] += y1 - y0
                break
        else:
            stripes.append([x0, x1, y1 - y0])
    tall = [s for s in stripes if s[2] >= max(0.2 * page_height, 8 * em)]
    if len(tall) < 2:
        return 1
    # count stripes that are side by side (non-overlapping in x)
    tall.sort()
    n, last_x1 = 0, -1e9
    for s in tall:
        if s[0] >= last_x1 - 1:
            n += 1
            last_x1 = s[1]
    return max(1, n)
