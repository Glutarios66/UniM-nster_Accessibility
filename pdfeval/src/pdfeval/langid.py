"""Transparente Stoppwort-Spracherkennung (deterministisch, ohne Modell)."""

from __future__ import annotations

import re
from collections import Counter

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
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
BCP47 = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z]{4})?(-([A-Za-z]{2}|\d{3}))?(-[A-Za-z0-9]{5,8}|-\d[A-Za-z0-9]{3})*$")


def detect(text: str) -> tuple[str | None, float, int]:
    words = [w.lower() for w in WORD.findall(text)]
    if not words:
        return None, 0.0, 0
    scores: Counter = Counter()
    for w in words:
        for lang, sw in STOPWORDS.items():
            if w in sw:
                scores[lang] += 1
    if not scores:
        return None, 0.0, len(words)
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))  # deterministic tie-break
    best, s1 = ranked[0]
    s2 = ranked[1][1] if len(ranked) > 1 else 0
    coverage = s1 / len(words)
    margin = (s1 - s2) / s1
    conf = min(1.0, margin * min(1.0, coverage * 3) * min(1.0, len(words) / 30))
    return best, round(conf, 3), len(words)


def valid_bcp47(tag: str | None) -> bool:
    return bool(tag) and bool(BCP47.match(tag.strip()))
