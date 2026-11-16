"""ADR-0015: fewer false positives in PER-11-D2, PER-04-D2, UND-09-D1, PER-03-S1 - each with a case that must stay a
failure (the real barrier is still found) and a case that must no longer fail."""

from __future__ import annotations

from types import SimpleNamespace as NS

from pdfeval.checks import content, interactive


def line(text, mcid, page=0, bbox=(50, 100, 300, 112), invisible=False):
    return NS(page=page, text=text, bbox=bbox, size=10, fonts=[], mcids=[mcid], artifact_ratio=0.0, invisible=invisible, bold=False)


class Ctx:
    """Minimal check context: lines with MCIDs, one structure element per MCID, element roles and texts."""

    def __init__(self, lines, roles_by_mcid, elems=(), fields=(), annots=()):
        self.roles = roles_by_mcid
        pages = [NS(index=0, lines=list(lines), annots=list(annots), paints=[], width=600, height=800)]
        self.facts = NS(pages=pages, has_struct_tree=True, fields=list(fields),
                        elem_text=lambda idx, n=200: elems[idx][1], elem_pages=lambda idx: [0])
        self._elems = elems

    def elem_of_mcid(self, page, m):
        return m if m in self.roles else None

    def ancestors_roles(self, idx):
        return self.roles[idx]

    def elems_with_role(self, *roles):
        return [NS(idx=i) for i, (r, _) in enumerate(self._elems) if r in roles]


def statuses(findings):
    return [f.status for f in findings]


def test_equation_numbers_are_not_lists_but_real_lists_are_still_checked():
    eq = [line(f"({i}) Equation {i}", i) for i in (1, 2, 3)]
    roles = {i: ["Caption", "Sect", "Document"] for i in (1, 2, 3)}
    assert statuses(content.visual_lists_tagged(Ctx(eq, roles), None)) == ["not_applicable"]
    # the same numbering as untagged paragraphs is still a visual list that is not tagged as a list
    plain = {i: ["P", "Sect"] for i in (1, 2, 3)}
    assert statuses(content.visual_lists_tagged(Ctx(eq, plain), None)) == ["fail", "fail", "fail"]
    items = [line(f"{i}. Item {i}", 10 + i) for i in (1, 2)]
    assert statuses(content.visual_lists_tagged(Ctx(items, {11: ["LI", "L"], 12: ["P"]}), None)) == ["pass", "fail"]


def test_extra_figure_title_is_not_a_missing_caption():
    title = line("Figure 2. Example detection coverage", 1, bbox=(50, 409, 328, 422))
    cap = line("Figure 2. Illustrative bar chart: Parsing 67%", 2, bbox=(50, 184, 518, 206))
    elems = [("Caption", "Figure 2. Illustrative bar chart: Parsing 67%")]
    ctx = Ctx([title, cap], {1: ["P", "Sect"], 2: ["Caption", "Figure"]}, elems=elems)
    assert statuses(content.caption_text_tagged(ctx, None)) == ["not_applicable", "pass"]
    # a caption line whose figure has no tagged caption with that number is still a failure
    other = line("Figure 3. Untagged caption", 3)
    ctx = Ctx([other], {3: ["P"]}, elems=elems)
    assert statuses(content.caption_text_tagged(ctx, None)) == ["fail"]
    # "Table 2" is not covered by a tagged "Figure 2" caption
    ctx = Ctx([line("Table 2. Results", 4)], {4: ["P"]}, elems=elems)
    assert statuses(content.caption_text_tagged(ctx, None)) == ["fail"]


def field(name, tu, required=True):
    return NS(name=name, ft="Tx", tu=tu, flags=2 if required else 0, aa={}, widgets=[(0, 0)])


def test_required_field_visible_hint_counts_and_contradiction_fails():
    annot = NS(rect=(245, 673, 525, 697))
    row = lambda text: [line(text, None, bbox=(50, 678, 200, 690))]
    ctx = Ctx(row("Full name (required):"), {}, fields=[field("full_name", "Full name")], annots=[annot])
    f = interactive.error_identification(ctx, None)
    assert statuses(f) == ["pass"] and "sichtbar" in f[0].message
    ctx = Ctx(row("Optional capabilities:"), {}, fields=[field("enable_ocr", "Enable OCR")], annots=[annot])
    f = interactive.error_identification(ctx, None)
    assert statuses(f) == ["fail"] and "optional" in f[0].message
    ctx = Ctx(row("Full name:"), {}, fields=[field("full_name", "Full name")], annots=[annot])
    assert statuses(interactive.error_identification(ctx, None)) == ["fail"]      # no hint anywhere: still a failure
    ctx = Ctx(row("Full name:"), {}, fields=[field("full_name", "Full name (Pflichtfeld)")], annots=[annot])
    assert statuses(interactive.error_identification(ctx, None)) == ["pass"]      # /TU hint as before
    ctx = Ctx(row("Email:"), {}, fields=[field("email", "Email", required=False)], annots=[annot])
    assert statuses(interactive.error_identification(ctx, None)) == ["not_applicable"]


def test_artifact_image_item_carries_tagged_ocr_text():
    from pdfeval.semantic import inputs
    ocr = [line("Scanned audit note", 5, bbox=(60, 600, 400, 612), invisible=True),
           line("untagged invisible", None, bbox=(60, 580, 400, 592), invisible=True)]
    ctx = Ctx(ocr, {5: ["P", "Sect"]})
    page = ctx.facts.pages[0]
    assert inputs._ocr_text_over(ctx, page, (0, 0, 600, 800)) == "Scanned audit note"
    assert inputs._ocr_text_over(ctx, page, (0, 0, 600, 100)) == ""


def test_numbered_headings_are_not_lists():
    """PER-11-D2 1.3.0: "1. Was ist ein Plagiat?" tagged as H2 is a heading, not an untagged list item; the same lines
    as paragraphs still fail, and real list items still pass."""
    heads = [line(f"{i}. Abschnitt {i}", i) for i in (1, 2, 3)]
    elems = [("H2", ""), ("H2", "1. Abschnitt 1"), ("H2", "2. Abschnitt 2"), ("H2", "3. Abschnitt 3")]
    assert statuses(content.visual_lists_tagged(Ctx(heads, {i: ["H2", "Sect"] for i in (1, 2, 3)}, elems=elems), None)) == ["not_applicable"]
    # numbered list items wrongly tagged as headings (sentences, trailing comma) are still failures
    items = [line("1. Wenn ein monatliches Einkommen über dem aktuellen Bedarfssatz liegt, wird kein Antrag bewilligt", 1),
             line("2. 1,40 € Beitrag für den Studierendensport,", 2),
             line("5. Ein Rechtsanspruch auf Rückerstattung besteht nicht.", 3),
             line("1. die Ordnung ist nicht ordnungsgemäß bekannt gemacht worden", 4)]
    long_elems = [("H5", "")] + [("H5", x.text) for x in items]
    assert statuses(content.visual_lists_tagged(Ctx(items, {i: ["H5"] for i in (1, 2, 3, 4)}, elems=long_elems), None)) == ["fail"] * 4
    assert statuses(content.visual_lists_tagged(Ctx(heads, {i: ["P", "Sect"] for i in (1, 2, 3)}), None)) == ["fail"] * 3
    bullets = [line(f"• Punkt {i}", 20 + i) for i in (1, 2)]
    assert statuses(content.visual_lists_tagged(Ctx(bullets, {21: ["H2"], 22: ["H2"]}), None)) == ["fail", "fail"]
