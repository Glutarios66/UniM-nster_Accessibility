"""D53: a column gutter narrower than col_gap_em (here 9 pt at 9.5 pt text, 0.95 em) is cut only between two blocks
of running text side by side (01030000000038.pdf); a title whose word gap lies over the gutter and label/value rows
are not cut (paper.pdf, test2.pdf in the 2026-11-20 check)."""

from __future__ import annotations

from pdfa11y.adapters.layout.xycut import Box, xycut


def words(x0, x1, y, n, size=9.5, tag=""):
    w = (x1 - x0) / n
    return [Box(x0 + i * w, y, x0 + (i + 1) * w - 3, y + size, size, f"{tag}{i}") for i in range(n)]


def two_columns(n_words=7, rows=6, gutter=9.0):
    left_x1 = 320.0
    out = []
    for r in range(rows):
        y = 200 - 12 * r
        out += words(94, left_x1, y, n_words, tag=f"L{r}-")
        out += words(left_x1 - 3 + gutter, 555, y, n_words, tag=f"R{r}-")   # empty stripe = gutter
    return out


def leaves_text(boxes, **kw):
    return [[b.item for b in leaf] for leaf in xycut(boxes, **kw)]


def test_narrow_gutter_between_running_text_columns_is_cut():
    boxes = two_columns()
    old = leaves_text(boxes, narrow_gap_em=0.0)
    new = leaves_text(boxes, narrow_gap_em=0.6)
    first_leaf_sides = {item[0] for item in new[0]}
    assert first_leaf_sides == {"L"}                       # the left column is read first, completely
    assert any({i[0] for i in leaf} == {"L", "R"} for leaf in old)   # before: rows of both columns in one leaf


def test_label_value_rows_are_not_cut():
    boxes = two_columns(n_words=2)                         # "Matriculation Number   123456"
    assert leaves_text(boxes, narrow_gap_em=0.6) == leaves_text(boxes, narrow_gap_em=0.0)


def test_larger_title_over_the_gutter_blocks_the_narrow_cut():
    boxes = two_columns()
    boxes += [Box(94, 230, 300, 246, 16.0, "T0"), Box(330, 230, 555, 246, 16.0, "T1")]   # title, gap at the gutter
    new = leaves_text(boxes, narrow_gap_em=0.6)
    flat = [i for leaf in new for i in leaf]
    assert flat.index("T1") < min(flat.index(i) for i in flat if i[0] in "LR")   # the whole title is read first
    assert [i for i in flat if i[0] == "T"] == ["T0", "T1"]
