"""ADR-0017: interleaved columns (PER-09-D3), implausible tables (PER-13-D3), ActualText against glyphs (UND-03-D3).
Each check has a case that must fail (the barrier) and one that must pass (no false alarm)."""

from __future__ import annotations

from types import SimpleNamespace as NS

from pdfeval.checks import content, structure, text


def glyphs_two_columns(order: str, rows: int = 6, words: int = 6):
    """Two columns of running text (x 90-320 and 330-560), `rows` lines each; `order` "rows" interleaves the columns
    line by line, "columns" reads the left column first."""
    out, seq = [], 0
    left = [(r, "L") for r in range(rows)]
    right = [(r, "R") for r in range(rows)]
    seqs = [x for pair in zip(left, right) for x in pair] if order == "rows" else left + right
    for r, side in seqs:
        x = 90.0 if side == "L" else 330.0
        y = 700.0 - 12 * r
        for w in range(words):
            for ch in range(5):
                out.append(NS(text="a", bbox=(x, y, x + 5, y + 9), size=9.0, seq=seq))
                x += 5
                seq += 1
            x += 4  # word gap 0.44 em
    return out


def test_interleaved_columns_are_found_but_column_by_column_reading_is_not():
    bad = structure.interleaved_columns(glyphs_two_columns("rows"))
    good = structure.interleaved_columns(glyphs_two_columns("columns"))
    assert bad is not None and bad[0] > 2           # 11 side changes
    assert good is not None and good[0] <= 2        # one change from the left to the right column


def test_labels_and_values_side_by_side_are_not_columns():
    """A title page with "Label  Value" rows (1-3 words per side) is read row by row on purpose."""
    assert structure.interleaved_columns(glyphs_two_columns("rows", words=2)) is None


class TableCtx:
    """Minimal context: one Table with rows of cells, optional Figure around it."""

    def __init__(self, cells: list[list[str]], table_box, fig_box=None):
        elems, texts, boxes = [], {}, {}

        def add(role, parent=None, attrs=None):
            e = NS(idx=len(elems), role=role, raw_role=role, children=[], parent=parent, attrs=attrs or {}, page=0)
            elems.append(e)
            if parent is not None:
                elems[parent].children.append(e.idx)
            return e
        t = add("Table")
        boxes[t.idx] = (0, table_box)
        for row in cells:
            tr = add("TR", t.idx)
            for c in row:
                cell = add("TD", tr.idx)
                texts[cell.idx] = c
        if fig_box is not None:
            f = add("Figure")
            boxes[f.idx] = (0, fig_box)
        self.facts = NS(elems=elems, elem_text=lambda i, n=200: texts.get(i, ""), elem_bbox=lambda i: boxes.get(i))

    def role(self, e):
        return e.role

    def elems_with_role(self, *roles):
        return [e for e in self.facts.elems if e.role in roles]

    def path_of(self, idx):
        return f"#{idx}"


def test_chart_read_as_table_fails_but_a_sparse_template_table_passes():
    chart = [["18", "", "", "", "26"], ["", "45", "", "", ""], ["", "", "81", "", ""], ["51", "", "", "", "73"]]  # 70 % empty
    assert content.tables_plausible(TableCtx(chart, (150, 550, 490, 750), fig_box=(140, 540, 500, 760)), None)[0].status == "fail"
    assert content.tables_plausible(TableCtx(chart, (150, 550, 490, 750)), None)[0].status == "fail"     # 70 % empty, no Figure
    template = [["Erste Spalten-Kopfzelle", "Zweite Spalten-Kopfzelle", ""], ["Erste Zeilen-Kopfzelle", "", ""],
                ["Zweite Zeilen-Kopfzelle", "", ""]]
    assert content.tables_plausible(TableCtx(template, (50, 400, 500, 500)), None)[0].status == "pass"  # 56 % empty


def test_actual_text_must_reproduce_the_glyphs():
    elems = [NS(idx=0, role="P", raw_role="P", actual_text="With this setup and more", attrs={}),
             NS(idx=1, role="H3", raw_role="H3", actual_text="written alternative L A", attrs={}),
             NS(idx=2, role="P", raw_role="P", actual_text="Ein- führung in die Theorie", attrs={})]
    glyphs = {0: "Withthissetupandmore", 1: "writtenalternative", 2: "Einführungin die Theorie"}
    ctx = NS(facts=NS(elems=elems, elem_text=lambda i, n=20000: glyphs[i]), role=lambda e: e.role,
             path_of=lambda i: f"#{i}")
    res = {f.element: f.status for f in text.actual_text_matches_content(ctx, None)}
    assert res == {"#0": "pass", "#1": "fail", "#2": "pass"}   # spaces and hyphens may differ, letters may not
