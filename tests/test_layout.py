"""Layout heuristics: XY-cut column handling."""

from pdfa11y.adapters.layout.xycut import Box, CutStats, xycut


def _line(y, x0, x1, label):
    return Box(x0, y, x1, y + 10, 10.0, label)


def test_two_columns_read_column_by_column():
    boxes = []
    for i in range(10):  # aligned baselines in both columns
        boxes.append(_line(700 - 14 * i, 50, 280, f"L{i}"))
        boxes.append(_line(700 - 14 * i, 310, 540, f"R{i}"))
    order = [b.item for leaf in xycut(boxes) for b in leaf]
    assert order == [f"L{i}" for i in range(10)] + [f"R{i}" for i in range(10)]


def test_bullet_column_is_not_a_text_column():
    boxes = []
    for i in range(5):  # bullet glyph with an 18pt gap before the item text
        boxes.append(_line(700 - 20 * i, 60, 62, f"B{i}"))
        boxes.append(_line(700 - 20 * i, 80, 400, f"T{i}"))
    stats = CutStats()
    order = [b.item for leaf in xycut(boxes, stats=stats) for b in leaf]
    assert stats.vertical_cuts == 0
    assert order.index("B1") > order.index("T0")  # item by item, not all bullets first
