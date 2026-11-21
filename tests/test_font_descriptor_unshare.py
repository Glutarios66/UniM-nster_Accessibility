"""D61: non-embedded fonts that share one FontDescriptor get their own copy before a subset is embedded."""

from __future__ import annotations

from collections import defaultdict

import pikepdf

from pdfa11y.adapters.writer.ua_fixups import _unshare_descriptors


def test_shared_descriptor_is_copied_for_the_second_shown_font():
    pdf = pikepdf.new()
    fd = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.FontDescriptor, FontName=pikepdf.Name("/ArialMT"),
                                              Flags=32))
    f0 = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.TrueType,
                                              BaseFont=pikepdf.Name("/ArialMT"), FontDescriptor=fd))
    f1 = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.TrueType,
                                              BaseFont=pikepdf.Name("/ArialMT"), FontDescriptor=fd))
    fonts = {f0.objgen: f0, f1.objgen: f1}
    changes: dict[str, int] = defaultdict(int)
    _unshare_descriptors(pdf, fonts, {f0.objgen: {48, 49}, f1.objgen: {57, 84}}, changes)
    assert f0.FontDescriptor.objgen == fd.objgen and f1.FontDescriptor.objgen != fd.objgen
    assert f1.FontDescriptor.FontName == "/ArialMT" and changes["font_descriptors_unshared"] == 1


def test_embedded_or_unshown_fonts_are_left_alone():
    pdf = pikepdf.new()
    fd = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.FontDescriptor, FontFile2=pdf.make_stream(b"x")))
    f0 = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, FontDescriptor=fd))
    f1 = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, FontDescriptor=fd))
    changes: dict[str, int] = defaultdict(int)
    _unshare_descriptors(pdf, {f0.objgen: f0, f1.objgen: f1}, {f0.objgen: {48}, f1.objgen: {49}}, changes)
    assert f1.FontDescriptor.objgen == fd.objgen and not changes  # already embedded: nothing to subset
