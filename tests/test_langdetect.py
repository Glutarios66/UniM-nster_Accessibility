"""Language detection: lingua (default) and the stop-word fallback."""

from pdfa11y.adapters.enrich.langdetect import detect


def test_lingua_short_passages():
    assert detect("Please register online before the semester starts.")[:1] == ("en",)
    lang, conf, _, method = detect("Die Anmeldung erfolgt online vor Semesterbeginn.")
    assert (lang, method) == ("de", "lingua") and conf >= 0.9
    # the stop-word lists get this wrong ("fr"/None in T4); lingua does not
    assert detect("Einführungsveranstaltungen der Fachbereiche")[0] == "de"


def test_stopword_fallback_selectable():
    assert detect("Das ist ein Test und der Text ist auf Deutsch.", "stopwords")[3] == "stopwords"


def test_mixed_language_paragraph_gets_span_lang(tmp_path, svc):
    """D33 (GPT.pdf p. 2): one paragraph with a German, an English and a Turkish line in an English document. The
    German and Turkish lines become Spans with /Lang; the paragraph keeps the document language."""
    import pikepdf

    from pdfa11y.devtools.inspect import structure_tree
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    lines = ["The following passage mixes three languages in one paragraph for the test.",
             "Deutsch: Die Pr\\374fung enth\\344lt Umlaute und ist in deutscher Sprache geschrieben.",
             "English: A screen reader should read the document in the right order.",
             "Turkce: Erisilebilir belge dogru okuma sirasi gerektirir ve bu cok onemlidir."]
    body = " ".join(f"BT /F1 11 Tf 72 {700 - 14 * k} Td ({t}) Tj ET" for k, t in enumerate(lines))
    pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                     Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                                                     Contents=pdf.make_stream(body.encode("latin-1")))))
    pdf.Root.Lang = pikepdf.String("en")
    src = tmp_path / "mixed.pdf"
    pdf.save(src)
    rs = svc.process_file(src, "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    nodes = []

    def walk(n, parent=None):
        if isinstance(n, dict):
            if n.get("role"):
                nodes.append((n["role"], n.get("lang"), parent))
            for k in n.get("kids") or []:
                walk(k, n.get("role") or parent)
    for n in structure_tree(rs.output_pdf)["tree"]:
        walk(n)
    spans = {(lang, parent) for role, lang, parent in nodes if role == "Span" and lang}
    assert spans == {("de", "P"), ("tr", "P")}, nodes
    assert not any(role == "P" and lang for role, lang, _ in nodes)  # the paragraph keeps the document language
    d = [x for x in svc.get_run(rs.run_id)["decisions"] if x["rule"] == "lang.mixed_paragraph"]
    assert d and d[0]["outcome"] == "en,de,en,tr"


def test_cover_display_text_becomes_title(tmp_path, svc):
    """D35 (lehrreich): no metadata title, a cover in display type ("LEHR-" / "REICH" + subtitle) with small labels
    around it; the first H1 is on page 2. Title = display text with the line-break hyphen resolved + subtitle."""
    import pikepdf
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    res = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    cover = ("BT /F1 9 Tf 60 520 Td (Geowissenschaften) Tj ET BT /F1 9 Tf 400 520 Td (Biologie) Tj ET "
             "BT /F1 54 Tf 150 470 Td (LEHR-) Tj ET BT /F1 54 Tf 150 415 Td (REICH) Tj ET "
             "BT /F1 22 Tf 150 380 Td (Einblicke in die Fachbereiche) Tj ET BT /F1 9 Tf 60 300 Td (Physik) Tj ET")
    body = "BT /F1 18 Tf 72 760 Td (Vorwort) Tj ET " + " ".join(
        f"BT /F1 10 Tf 72 {730 - 14 * k} Td (This is body text line {k} of the foreword of the brochure.) Tj ET"
        for k in range(30))
    for content in (cover, body):
        pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                         Resources=res, Contents=pdf.make_stream(content.encode()))))
    pdf.Root.Lang = pikepdf.String("de")
    src = tmp_path / "cover.pdf"
    pdf.save(src)
    rs = svc.process_file(src, "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    with pikepdf.open(rs.output_pdf) as out:
        assert str(out.docinfo.get("/Title")) == "LEHRREICH – Einblicke in die Fachbereiche"
    d = [x for x in svc.get_run(rs.run_id)["decisions"] if x["rule"] == "title.from_cover"]
    assert d
