"""D34: text below the WCAG contrast ratio on a uniform background gets a darker colour of the same hue."""

from __future__ import annotations

import pikepdf

from pdfa11y.adapters.enrich.contrast import parse_color, ratio, repaired, to_rgb


def test_repaired_colour_reaches_the_ratio_with_the_smallest_change():
    fg, bg = (0.784, 0.784, 0.784), (0.964, 0.964, 0.964)  # GPT.pdf p. 9: 1.55:1
    assert ratio(fg, bg) < 2
    new = repaired(fg, bg, 4.8)
    assert new is not None and 4.8 <= ratio(new, bg) < 5.0
    assert new[0] == new[1] == new[2]  # gray stays gray (same hue)
    orange = repaired((0.898, 0.541, 0.259), (1.0, 1.0, 1.0), 4.8)
    assert orange and orange[0] > orange[1] > orange[2]  # still orange, only darker
    assert repaired((0.2, 0.2, 0.2), (0.5, 0.5, 0.5), 21) is None  # impossible target
    assert to_rgb(parse_color("0,0,0,1")) == (0.0, 0.0, 0.0) and parse_color("x") is None


def _pdf(path, colorspace_ops: bool = False):
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    pale = "/DeviceRGB cs 0.8 0.8 0.8 sc" if colorspace_ops else "0.8 0.8 0.8 rg"
    body = (f"BT /F1 12 Tf {pale} 72 700 Td (Pale text that is hard to read on white paper.) Tj ET "
            "BT /F1 12 Tf 0 0 0 rg 72 660 Td (Dark text that is easy to read on white paper.) Tj ET")
    pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                     Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                                                     Contents=pdf.make_stream(body.encode()))))
    pdf.Root.Lang = pikepdf.String("en")
    pdf.save(path)
    return path


def _fill_before_text(pdf_path) -> list[tuple]:
    """Fill colour operators that directly precede a text-showing operator."""
    out = []
    with pikepdf.open(pdf_path) as pdf:
        ops = list(pikepdf.parse_content_stream(pdf.pages[0]))
        for k, (operands, op) in enumerate(ops):
            if str(op) == "Tj":
                prev = [(str(o), [float(x) for x in a]) for a, o in ops[max(0, k - 3):k] if str(o) in ("rg", "g", "k")]
                out.append(prev[-1] if prev else None)
    return out


def test_pale_text_recoloured_dark_text_unchanged(tmp_path, svc):
    rs = svc.process_file(_pdf(tmp_path / "pale.pdf"), "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    d = [x for x in svc.get_run(rs.run_id)["decisions"] if x["rule"] == "contrast.repair"]
    assert len(d) == 1 and "Pale text" in d[0]["features"]["text"]
    fills = _fill_before_text(rs.output_pdf)
    pale, dark = fills[0], fills[1]
    assert pale[0] == "rg" and ratio(tuple(pale[1]), (1.0, 1.0, 1.0)) >= 4.5
    assert dark == ("rg", [0.0, 0.0, 0.0])
    with pikepdf.open(rs.output_pdf) as pdf:  # the original colour is restored after the text
        ops = [(str(o), [float(x) for x in a] if str(o) == "rg" else a) for a, o in pikepdf.parse_content_stream(pdf.pages[0])]
    k = next(i for i, (o, _) in enumerate(ops) if o == "Tj")
    assert ("rg", [0.8, 0.8, 0.8]) in ops[k + 1:k + 3]


def test_page_with_colour_space_operators_is_left_alone(tmp_path, svc):
    rs = svc.process_file(_pdf(tmp_path / "cs.pdf", colorspace_ops=True), "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    # the colour is either unknown to the layout stage or the writer skips the page: nothing is recoloured
    assert not [x for x in svc.get_run(rs.run_id)["decisions"] if x["rule"] == "contrast.repair"] or \
        __import__("json").loads((rs.run_dir / "write_mapping.json").read_text()).get("contrast_pages_skipped_colorspace") == 1
    with pikepdf.open(rs.output_pdf) as pdf:
        assert not any(str(o) == "rg" and [float(x) for x in a] != [0.0, 0.0, 0.0]
                       for a, o in pikepdf.parse_content_stream(pdf.pages[0]))


def test_writer_skips_overrides_on_pages_with_colour_space_operators():
    from types import SimpleNamespace as NS

    from pdfa11y.adapters.writer.pikepdf_writer import _color_overrides
    span = NS(fill_override="0.4,0.4,0.4", color="0.8,0.8,0.8", op_index=3)
    ir = NS(pages=[NS(spans=[span])])
    pdf = pikepdf.new()
    plain = list(pikepdf.parse_content_stream(pdf.make_stream(b"BT 0.8 0.8 0.8 rg (a) Tj ET")))
    with_cs = list(pikepdf.parse_content_stream(pdf.make_stream(b"BT /DeviceRGB cs 0.8 0.8 0.8 sc (a) Tj ET")))
    totals: dict = {}
    over = _color_overrides(ir, 0, plain, totals)
    assert list(over) == [3] and str(over[3][0][0].operator) == "rg" and str(over[3][1][0].operator) == "rg"
    assert _color_overrides(ir, 0, with_cs, totals) == {} and totals["contrast_pages_skipped_colorspace"] == 1
