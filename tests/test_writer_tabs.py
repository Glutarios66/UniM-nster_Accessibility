"""D36: a /Tabs value that does not exist in the file's PDF version (/W, /A are PDF 2.0) is replaced by /S."""

from __future__ import annotations

import json

import pikepdf


def _pdf(path, tabs: str):
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    for text in ("First page without annotations.", "Second page without annotations."):
        pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(
            Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842], Tabs=pikepdf.Name(tabs),
            Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
            Contents=pdf.make_stream(f"BT /F1 12 Tf 72 700 Td ({text}) Tj ET".encode()))))
    pdf.Root.Lang = pikepdf.String("en")
    pdf.save(path, min_version="1.7")
    return path


def test_pdf20_tabs_value_in_pdf17_file_becomes_s(tmp_path, svc):
    rs = svc.process_file(_pdf(tmp_path / "w.pdf", "/W"), "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    with pikepdf.open(rs.output_pdf) as pdf:
        assert str(pdf.pdf_version) < "2.0"
        assert [str(p.obj.get("/Tabs")) for p in pdf.pages] == ["/S", "/S"]
    assert json.loads((rs.run_dir / "write_mapping.json").read_text())["tabs_invalid_for_version_fixed"] == 2


def test_valid_tabs_value_on_page_without_annotations_is_kept(tmp_path, svc):
    rs = svc.process_file(_pdf(tmp_path / "r.pdf", "/R"), "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    with pikepdf.open(rs.output_pdf) as pdf:
        assert [str(p.obj.get("/Tabs")) for p in pdf.pages] == ["/R", "/R"]
