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


def _side_by_side_rows(left: Sequence[Box[T]], right: Sequence[Box[T]], em: float) -> int:
    """Rows (clustered by vertical centre, 0.5 em) of the left side that have text of the right side at the same
    height: the mark of two text columns."""
    lc = sorted((b.y0 + b.y1) / 2 for b in left)
    rc = [(b.y0 + b.y1) / 2 for b in right]
    rows: list[float] = []
    for c in lc:
        if not rows or c - rows[-1] > 0.5 * em:
            rows.append(c)
    return sum(1 for c in rows if any(abs(c - r) <= 0.5 * em for r in rc))


def _rows(side: Sequence[Box[T]], em: float) -> list[list[Box[T]]]:
    rows: list[list[Box[T]]] = []
    for b in sorted(side, key=lambda b: (b.y0 + b.y1) / 2):
        c = (b.y0 + b.y1) / 2
        if rows and abs(c - (rows[-1][0].y0 + rows[-1][0].y1) / 2) <= 0.5 * em:
            rows[-1].append(b)
        else:
            rows.append([b])
    return rows


def _running_text(side: Sequence[Box[T]], em: float) -> bool:
    """Rows of running text: in the median they fill >= 80 % of the side's width and hold >= 4 words (labels and
    values of a form or a title page hold 1-3)."""
    rows = _rows(side, em)
    words = sorted(len(r) for r in rows)
    return _row_fill(side, em) >= 0.8 and bool(words) and words[len(words) // 2] >= 4


def _row_fill(side: Sequence[Box[T]], em: float) -> float:
    """Median share of the side's width that its text rows cover (running text: close to 1; labels, values and
    other short items: much less)."""
    x0, x1 = min(b.x0 for b in side), max(b.x1 for b in side)
    width = max(x1 - x0, 1e-6)
    rows: list[list[Box[T]]] = []
    for b in sorted(side, key=lambda b: (b.y0 + b.y1) / 2):
        c = (b.y0 + b.y1) / 2
        if rows and abs(c - (rows[-1][0].y0 + rows[-1][0].y1) / 2) <= 0.5 * em:
            rows[-1].append(b)
        else:
            rows.append([b])
    fills = sorted((max(b.x1 for b in r) - min(b.x0 for b in r)) / width for r in rows)
    return fills[len(fills) // 2] if fills else 0.0


def _justified_cut(boxes: Sequence[Box[T]], gap: tuple[float, float], em: float, max_gap_em: float = 4.0,
                   ratio: float = 1.3) -> bool:
    """D68: the gap lies inside lines of justified text, not between columns. Every row that has text on both sides
    of the gap stretches its word spaces evenly: at least three other word gaps (>= 0.25 em), none wider than
    ``max_gap_em``, and the candidate gap at most ``ratio`` x their median (justification widens every space of a
    line by the same amount). A column gutter is wider than the word gaps beside it (wissen_leben p. 7: gutter
    15.6 pt, stretched word gaps 9.2-9.6 pt); "Title      Page 3" has one wide gap and narrow ones. (gesamt_mit_db2522 p. 13: "(3) Die
    Gleichstellungsbeauftragte nimmt beratend an den Sitzungen der" with 1.5-3 em spaces was cut into columns.)"""
    w = gap[1] - gap[0]
    if w > max_gap_em * em:
        return False
    cut = (gap[0] + gap[1]) / 2
    crossing = [r for r in _rows(boxes, em) if any(b.x1 <= cut for b in r) and any(b.x0 >= cut for b in r)]
    if not crossing:
        return False
    for r in crossing:
        r = sorted(r, key=lambda b: b.x0)
        pairs = [(a.x1, b.x0) for a, b in zip(r, r[1:]) if b.x0 - a.x1 >= 0.25 * em]
        if any(e - s > max_gap_em * em for s, e in pairs):
            return False  # the row also spans a real gutter (several columns side by side)
        others = [e - s for s, e in pairs if not (s <= cut <= e)]  # word gaps of the row besides the candidate
        if len(others) < 3 or w > ratio * sorted(others)[len(others) // 2]:
            return False
    return True


def xycut(boxes: Sequence[Box[T]], col_gap_em: float = 1.2, min_hgap_em: float = 0.15,
          stats: Optional[CutStats] = None, depth: int = 0, narrow_gap_em: float = 0.0) -> list[list[Box[T]]]:
    """``narrow_gap_em`` (> 0, D53): a vertical gap narrower than ``col_gap_em`` but at least this wide is a column
    gutter only between two wide blocks of running text (each >= 8 em wide, >= half the region high, rows filling
    >= 80 % of the block's width and holding >= 4 words in the median) with >= 4 rows of text side by side, and only where no text is larger
    than 1.15 em (a title whose word gap happens to lie over the gutter must not be cut); 0 = only the
    ``col_gap_em`` rule."""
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
    if best_v is not None and narrow_gap_em > 0 and narrow_gap_em * em <= best_v[1] - best_v[0] < col_gap_em * em:
        cut = (best_v[0] + best_v[1]) / 2
        left = [b for b in boxes if b.x1 <= cut]
        right = [b for b in boxes if b.x0 >= cut]
        if left and right:
            lh = max(b.y1 for b in left) - min(b.y0 for b in left)
            rh = max(b.y1 for b in right) - min(b.y0 for b in right)
            lw = max(b.x1 for b in left) - min(b.x0 for b in left)
            rw = max(b.x1 for b in right) - min(b.x0 for b in right)
            v_ok = (min(lw, rw) >= 8.0 * em and lh >= 0.5 * height and rh >= 0.5 * height
                    and max(b.size for b in boxes) <= 1.15 * em
                    and _side_by_side_rows(left, right, em) >= 4
                    and _running_text(left, em) and _running_text(right, em))
    elif best_v is not None and best_v[1] - best_v[0] >= col_gap_em * em:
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
            v_ok = wide_enough and (single_band or (lh >= 0.25 * height and rh >= 0.25 * height)) \
                and not _justified_cut(boxes, best_v, em)
    if v_ok:
        stats.vertical_cuts += 1
        cut = (best_v[0] + best_v[1]) / 2
        left = [b for b in boxes if b.x1 <= cut]
        right = [b for b in boxes if b.x0 >= cut]
        if height > 4 * em:
            # count columns at this level (left part may itself be split again)
            stats.column_bands.append((ymin, ymax, 2))
        return (xycut(left, col_gap_em, min_hgap_em, stats, depth + 1, narrow_gap_em)
                + xycut(right, col_gap_em, min_hgap_em, stats, depth + 1, narrow_gap_em))

    hgaps = _gaps([(b.y0, b.y1) for b in boxes])
    best_h = max(hgaps, key=lambda g: g[1] - g[0], default=None)
    if best_h is not None and best_h[1] - best_h[0] >= min_hgap_em * em:
        stats.horizontal_cuts += 1
        cut = (best_h[0] + best_h[1]) / 2
        top = [b for b in boxes if b.y0 >= cut]
        bottom = [b for b in boxes if b.y1 <= cut]
        return (xycut(top, col_gap_em, min_hgap_em, stats, depth + 1, narrow_gap_em)
                + xycut(bottom, col_gap_em, min_hgap_em, stats, depth + 1, narrow_gap_em))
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
