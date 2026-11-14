"""D38: an outline that is not grounded in its pages is rebuilt from the headings."""

from __future__ import annotations

import pikepdf

from pdfa11y.adapters.writer.pikepdf_writer import outline_grounding


def test_outline_grounding_separates_file_names_from_author_titles():
    pages = ["Inhalt Seite Prüfungsordnung", "§ 1 Geltungsbereich Diese Ordnung gilt", "Text structure, headings & lists"]
    assert outline_grounding([("Inhalt16", 0), ("Gesamt", 1), ("2025-03-05-Digitalisierungsleitlinie", 1)], pages) == (0, 3)
    assert outline_grounding([("§ 1 Geltungsbereich", 1), ("Text structure and lists", 2)], pages) == (2, 2)
    assert outline_grounding([("Somewhere", None)], pages) == (0, 0)  # unresolvable targets are not judged


def _pdf(path, bookmarks: list[str]):
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    bold = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name("/Helvetica-Bold"), Encoding=pikepdf.Name.WinAnsiEncoding))
    body = ("Diese Ordnung regelt das Studium und die Pruefungen im weiterbildenden Zertifikatsstudium der Universitaet. "
            "Sie gilt fuer alle Studierenden, die nach dem Inkrafttreten eingeschrieben werden.")
    for k, head in enumerate(["Geltungsbereich", "Ziele des Studiums", "Zustaendigkeit"]):
        ops = f"BT /F2 12 Tf 72 760 Td (Paragraph {k + 1} {head}) Tj ET " + " ".join(
            f"BT /F1 10 Tf 72 {730 - 14 * i} Td ({body[i * 60:(i + 1) * 60]}) Tj ET" for i in range(4))
        pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(
            Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
            Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font, F2=bold)),
            Contents=pdf.make_stream(ops.encode("latin-1")))))
    with pdf.open_outline() as outline:
        for k, t in enumerate(bookmarks):
            outline.root.append(pikepdf.OutlineItem(t, k))
    pdf.Root.Lang = pikepdf.String("de")
    pdf.save(path)
    return path


def _titles(path) -> list[str]:
    with pikepdf.open(path) as pdf, pdf.open_outline() as outline:
        return [str(i.title) for i in outline.root]


def test_file_name_outline_is_rebuilt_from_headings(tmp_path, svc):
    rs = svc.process_file(_pdf(tmp_path / "merged.pdf", ["Inhalt16", "Gesamt_2025.docx"]), "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    titles = _titles(rs.output_pdf)
    assert "Inhalt16" not in titles and any("Geltungsbereich" in t for t in titles), titles
    assert [d for d in svc.get_run(rs.run_id)["decisions"] if d["rule"] == "writer.outline_replaced"]


def test_grounded_author_outline_is_kept(tmp_path, svc):
    own = ["Geltungsbereich", "Ziele", "Zustaendigkeit"]
    rs = svc.process_file(_pdf(tmp_path / "own.pdf", own), "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    assert _titles(rs.output_pdf) == own
