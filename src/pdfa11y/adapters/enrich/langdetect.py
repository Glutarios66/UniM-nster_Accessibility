"""Small transparent stop-word language identifier (no external model).

Returns BCP-47 primary tags.  Accuracy is adequate for document-level
language of running text (>= ~30 words); for shorter strings confidence is low
and callers should not override document language.
"""

from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

STOPWORDS: dict[str, set[str]] = {
    "en": set("the of and to in is that for it as with was on be by this are or from at an which not have has but can".split()),
    "de": set("der die und in den von zu das mit sich des auf für ist im dem nicht ein eine als auch es an werden aus".split()),
    "fr": set("le la les de des et en un une du est que pour dans qui sur par au pas plus ne se avec ce sont".split()),
    "es": set("el la de que y en los del se las por un para con una su al lo como más pero sus es".split()),
    "it": set("il di che e la per in un una del non sono della le si con al dei gli da è".split()),
    "nl": set("de het een en van in is dat op te zijn voor met die niet aan er ook als bij".split()),
    "tr": set("ve bir bu da de için ile olarak çok daha gibi olan en ama ya veya kadar sonra her".split()),
    "pt": set("de a o que e do da em um para é com não uma os no se na por mais as dos".split()),
}
WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


def detect_language(text: str) -> tuple[str | None, float, int]:
    """Return (lang, confidence 0..1, number of words considered)."""
    words = [w.lower() for w in WORD_RE.findall(text)]
    if not words:
        return None, 0.0, 0
    scores: Counter[str] = Counter()
    for w in words:
        for lang, sw in STOPWORDS.items():
            if w in sw:
                scores[lang] += 1
    if not scores:
        return None, 0.0, len(words)
    (best, s1), *rest = scores.most_common()
    s2 = rest[0][1] if rest else 0
    hits = sum(scores.values())
    coverage = s1 / max(len(words), 1)
    margin = (s1 - s2) / max(s1, 1)
    conf = min(1.0, margin * min(1.0, coverage * 3) * min(1.0, len(words) / 30))
    _ = hits
    return best, round(conf, 3), len(words)


# ---------------------------------------------------------------------------
# lingua (Apache-2.0): statistical n-gram models; technology test T4: 100 % vs 71 % (stop words) on 84 segments
# ---------------------------------------------------------------------------

LINGUA_LANGS = ("de", "en", "fr", "es", "it", "nl", "tr", "pt")  # the same candidate set as the stop-word lists


@lru_cache(maxsize=4)
def _lingua(langs: tuple[str, ...]):
    from lingua import IsoCode639_1, LanguageDetectorBuilder
    return LanguageDetectorBuilder.from_iso_codes_639_1(*[getattr(IsoCode639_1, l.upper()) for l in langs]).build()


def lingua_available() -> bool:
    try:
        import lingua  # noqa: F401
        return True
    except ImportError:
        return False


def detect_language_lingua(text: str, langs: tuple[str, ...] = LINGUA_LANGS) -> tuple[str | None, float, int]:
    """Return (lang, confidence 0..1, number of words) like ``detect_language``; confidence is lingua's value."""
    words = WORD_RE.findall(text)
    if not words:
        return None, 0.0, 0
    vals = _lingua(tuple(langs)).compute_language_confidence_values(text[:20000])
    if not vals:
        return None, 0.0, len(words)
    best = vals[0]
    return best.language.iso_code_639_1.name.lower(), round(float(best.value), 3), len(words)


def detect(text: str, method: str = "lingua") -> tuple[str | None, float, int, str]:
    """Dispatch; returns (lang, confidence, words, method actually used)."""
    if method == "lingua" and lingua_available():
        return (*detect_language_lingua(text), "lingua")
    return (*detect_language(text), "stopwords")
