"""Übereinstimmung zwischen GenAI-Bewertung und menschlicher Annotation.

Eingabe: CSV nach reference/annotation_template.csv (eine Zeile je bewertetem Item, Spalte human_score 0–4).
Es werden KEINE Annotationen erzeugt oder geschätzt; fehlende Werte werden übersprungen.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional


def _ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = r
        i = j + 1
    return ranks


def spearman(a: list[float], b: list[float]) -> Optional[float]:
    if len(a) < 3:
        return None
    ra, rb = _ranks(a), _ranks(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra) ** 0.5
    vb = sum((y - mb) ** 2 for y in rb) ** 0.5
    return None if va == 0 or vb == 0 else round(cov / (va * vb), 4)


def weighted_kappa(a: list[int], b: list[int], k: int = 5) -> Optional[float]:
    """Quadratisch gewichtetes Cohen's Kappa für Ordinalskalen 0..k-1."""
    n = len(a)
    if n < 2:
        return None
    obs = [[0.0] * k for _ in range(k)]
    for x, y in zip(a, b):
        obs[x][y] += 1
    ha = [sum(obs[i]) for i in range(k)]
    hb = [sum(obs[i][j] for i in range(k)) for j in range(k)]
    num = den = 0.0
    for i in range(k):
        for j in range(k):
            w = (i - j) ** 2 / (k - 1) ** 2
            num += w * obs[i][j]
            den += w * ha[i] * hb[j] / n
    return None if den == 0 else round(1 - num / den, 4)


def precision_recall(model_pass: list[bool], human_pass: list[bool]) -> dict[str, Optional[float]]:
    """'Positiv' = Mangel erkannt (fail)."""
    tp = sum(1 for m, h in zip(model_pass, human_pass) if not m and not h)
    fp = sum(1 for m, h in zip(model_pass, human_pass) if not m and h)
    fn = sum(1 for m, h in zip(model_pass, human_pass) if m and not h)
    return {"precision_fail": round(tp / (tp + fp), 4) if tp + fp else None, "recall_fail": round(tp / (tp + fn), 4) if tp + fn else None,
            "n": len(model_pass)}


def compute_agreement(annotations: Path, reports: list[Path], threshold: int = 3) -> dict[str, Any]:
    model: dict[tuple[str, str, str], float] = {}
    for rp in reports:
        rep = json.loads(Path(rp).read_text())
        for q in rep["requirements"]:
            for r in q["rules"]:
                if r.get("semantic"):
                    for it in r["semantic"]["items"]:
                        if it["status"] == "scored":
                            model[(rep["input"]["sha256"], r["rule_id"], it["item_id"])] = it["median"]
    pairs: dict[str, list[tuple[float, int]]] = defaultdict(list)
    skipped = 0
    with open(annotations, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            hs = (row.get("human_score") or "").strip()
            key = (row["document_sha256"], row["rule_id"], row["item_id"])
            if hs == "" or key not in model:
                skipped += 1
                continue
            pairs[row["rule_id"]].append((model[key], int(hs)))
    out = {"rules": {}, "skipped_rows": skipped,
           "note": "Nur reale menschliche Annotationen verwenden; das Framework erzeugt keine Annotationen."}
    for rule, ps in sorted(pairs.items()):
        m = [p[0] for p in ps]
        h = [p[1] for p in ps]
        out["rules"][rule] = {"n": len(ps), "spearman": spearman(m, h), "weighted_kappa": weighted_kappa([int(round(x)) for x in m], h),
                              **precision_recall([x >= threshold for x in m], [x >= threshold for x in h])}
    return out
