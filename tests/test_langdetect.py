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
