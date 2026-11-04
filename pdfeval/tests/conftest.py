from __future__ import annotations

import os
from pathlib import Path

import pytest

from pdfeval.validation.builder import build
from pdfeval.validation.mutations import MUTATIONS, apply

DATA = Path(__file__).parent / "data"
LOREM = ("Accessible documents allow people who use assistive technologies to perceive and understand the content of a page. "
         "Screen readers rely on the logical structure of a tagged PDF rather than on its visual layout. ")

GOOD = {"outline": True, "content": [
    {"kind": "heading", "level": 1, "text": "Annual Accessibility Report"},
    {"kind": "paragraph", "text": LOREM * 3},
    {"kind": "heading", "level": 2, "text": "Results of the programme"},
    {"kind": "figure", "caption": "Figure 1: Sales per quarter."},
    {"kind": "paragraph", "text": LOREM * 2},
    {"kind": "bullet_list", "items": ["First item of the list", "Second item of the list", "Third item of the list"]},
    {"kind": "table", "rows": [["Name", "Value"], ["Alpha", "1"], ["Beta", "2"]], "caption": "Table 1: Values."},
    {"kind": "link", "text": "Web Accessibility Initiative of the W3C"},
    {"kind": "text_field", "name": "email", "tu": "E-mail address"},
    {"kind": "artifact_text", "text": "Page 1"},
    {"kind": "heading", "level": 2, "text": "Conclusion"},
    {"kind": "paragraph", "text": LOREM * 2},
]}
MINIMAL = {"content": [{"kind": "heading", "level": 1, "text": "Short note"},
                       {"kind": "paragraph", "text": "This note uses the Portable Document Format (PDF). " + LOREM * 3}]}
UNTAGGED = {"doc": {"tagged": False, "marked": False, "lang": None, "title": None, "display_doc_title": False},
            "content": [{"kind": "heading", "level": 1, "text": "Annual Accessibility Report"},
                        {"kind": "paragraph", "text": LOREM * 3},
                        {"kind": "bullet_list", "items": ["First item", "Second item", "Third item"], "tag_as_list": False},
                        {"kind": "figure", "caption": "Figure 1: Sales per quarter."},
                        {"kind": "link", "text": "Web Accessibility Initiative", "tagged_annot": False}]}
DEFECTS = {"doc": {"tabs": None}, "page_duration": 5, "open_js": "this.getField('email').setFocus(); app.setTimeOut('x()', 3000);",
           "page_open_action": "SubmitForm",
           "content": [
               {"kind": "heading", "level": 1, "text": "Form with problems"},
               {"kind": "paragraph", "text": "Click the green button on the right to continue. " + LOREM},
               {"kind": "paragraph", "text": "Important: this sentence is highlighted only by colour in the running text.", "color": [0.8, 0, 0]},
               {"kind": "figure", "alt": "image"},
               {"kind": "figure", "alt": None},
               {"kind": "table", "rows": [["Name", "Value"], ["A", "1"]], "header_role": "TD"},
               {"kind": "bullet_list", "items": ["one", "two"], "numbering": None},
               {"kind": "link", "text": "x", "tagged_annot": False, "rect_size": [6, 6]},
               {"kind": "text_field", "name": "email", "tu": None, "in_struct": False},
               {"kind": "text_field", "name": "required_field", "tu": "Name", "required": True, "js_validate": "app.alert('bad');"},
               {"kind": "text_field", "name": "password", "tu": "Password", "password": True},
               {"kind": "media", "contents": None, "autoplay": True},
               {"kind": "heading", "level": 4, "text": "Skipped level"},
               {"kind": "untagged_text", "text": "This text is not tagged at all and lies outside marked content."},
           ]}
GERMAN_WITH_EN = {"doc": {"lang": "de-DE", "title": "Bericht"}, "content": [
    {"kind": "heading", "level": 1, "text": "Bericht über die Barrierefreiheit"},
    {"kind": "paragraph", "text": "Die Dokumente werden mit der Struktur und den Tags geprüft, die für die Ausgabe auf dem Bildschirm und für "
                                  "die Sprachausgabe nicht nur sinnvoll, sondern auch notwendig sind. Es ist wichtig, dass die Sprache "
                                  "korrekt gesetzt ist und dass alle Abschnitte in der richtigen Reihenfolge vorgelesen werden. " * 2},
    {"kind": "paragraph", "text": LOREM * 2},
]}


VARIOUS = {"doc": {"title": "untitled"}, "content": [
    {"kind": "heading", "level": 1, "text": "Various cases"},
    {"kind": "paragraph", "text": LOREM * 2, "color": [0.78, 0.78, 0.78]},
    {"kind": "link", "text": "Example website link", "uri": "www.example.org/no-scheme", "rect_size": [120, 24]},
    {"kind": "text_field", "name": "name", "tu": "Name (required)", "required": True},
    {"kind": "media", "contents": "Video: product demo with captions and transcript", "autoplay": False},
]}
LONG = {"outline": True, "content": [x for i in range(1, 7) for x in (
    {"kind": "heading", "level": 1 if i == 1 else 2, "text": f"Chapter {i} of the long report"},
    {"kind": "paragraph", "text": LOREM * 12})]}
LONG_NO_OUTLINE = {**LONG, "outline": False}


@pytest.fixture(scope="session")
def docs(tmp_path_factory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("docs")
    out = {name: build(spec, d / f"{name}.pdf") for name, spec in
           {"good": GOOD, "minimal": MINIMAL, "untagged": UNTAGGED, "defects": DEFECTS, "german_en": GERMAN_WITH_EN,
            "various": VARIOUS, "long": LONG, "long_no_outline": LONG_NO_OUTLINE}.items()}
    for m in MUTATIONS:
        try:
            out[f"mut_{m.id}"] = apply(out["good"], m, d / f"mut_{m.id}.pdf")
        except Exception:
            pass
    out["scanned"] = DATA / "scanned_untagged.pdf"
    out["scanned_ocr"] = DATA / "scanned_ocr_tagged.pdf"
    out["tagged_report"] = DATA / "tagged_report.pdf"
    return out


_CACHE: dict = {}


@pytest.fixture(scope="session")
def evaluated(docs):
    from pdfeval.runner import evaluate

    def get(name: str, **kw):
        key = (name, tuple(sorted(kw.items())))
        if key not in _CACHE:
            _CACHE[key] = evaluate(docs[name], verapdf_profiles=("ua2",), **kw)
        return _CACHE[key]
    return get


@pytest.fixture(autouse=True, scope="session")
def _env(tmp_path_factory):
    os.environ["PDFEVAL_CACHE_DIR"] = str(tmp_path_factory.mktemp("cache"))
    for k in ("PDFEVAL_PROVIDER", "PDFEVAL_MODEL", "ANTHROPIC_API_KEY"):
        os.environ.pop(k, None)


def rule(rep, rule_id):
    for q in rep.requirements:
        for r in q.rules:
            if r.rule_id == rule_id:
                return r
    raise KeyError(rule_id)
