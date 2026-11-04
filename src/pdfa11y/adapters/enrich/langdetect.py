"""Small transparent stop-word language identifier (no external model).

Returns BCP-47 primary tags.  Accuracy is adequate for document-level
language of running text (>= ~30 words); for shorter strings confidence is low
and callers should not override document language.
"""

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
