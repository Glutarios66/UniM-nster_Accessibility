"""Abgleich eigener deterministischer Prüfungen mit veraPDF (je Anforderung und Dokument)."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path


def own_status(q) -> str:
    rs = [r for r in q.rules if r.test_type == "D" and not r.rule_id.endswith("-V1") and r.status != "not_applicable"]
    if not rs:
        return "not_applicable"
    if any(r.status == "fail" for r in rs):
        return "fail"
    if any(r.status == "inconclusive" for r in rs):
        return "inconclusive"
    return "pass"


def compare(docs: dict[str, Path]) -> dict:
    from pdfeval.runner import evaluate
    table: dict[str, dict] = defaultdict(lambda: defaultdict(list))
    for name, path in docs.items():
        rep = evaluate(path, verapdf_profiles=("ua2",))
        for q in rep.requirements:
            v = next((r for r in q.rules if r.rule_id.endswith("-V1")), None)
            if v is None:
                continue
            o = own_status(q)
            key = f"{o}/{v.status}"
            detail = [f.message[:110] for f in v.findings if f.status == "fail"][:2]
            own_fail = [f"{r.rule_id}: {next((f.message for f in r.findings if f.status == 'fail'), '')[:90]}"
                        for r in q.rules if r.test_type == "D" and r.status == "fail" and not r.rule_id.endswith("-V1")][:2]
            table[q.id][key].append({"doc": name, "validator": detail, "own": own_fail})
    return table


def write(table: dict, out: Path) -> None:
    lines = ["| Anforderung | übereinstimmend (eigen/veraPDF) | abweichend | Dokumente mit Abweichung |", "|---|---|---|---|"]
    detail_lines = []
    for rid in sorted(table):
        agree = {k: len(v) for k, v in table[rid].items() if k.split("/")[0] == k.split("/")[1] or
                 (k.split("/")[0] == "not_applicable" and k.split("/")[1] == "not_applicable")}
        diff = {k: v for k, v in table[rid].items() if k not in agree}
        lines.append(f"| {rid} | {', '.join(f'{k}: {n}' for k, n in sorted(agree.items())) or '–'} | "
                     f"{', '.join(f'{k}: {len(v)}' for k, v in sorted(diff.items())) or '–'} | "
                     f"{'; '.join(sorted({x['doc'] for v in diff.values() for x in v}))[:160] or '–'} |")
        for k, v in sorted(diff.items()):
            for x in v[:3]:
                detail_lines.append(f"- **{rid}** `{k}` in `{x['doc']}` – veraPDF: {x['validator'] or '–'}; eigen: {x['own'] or '–'}")
    out.write_text("\n".join(lines) + "\n\n### Einzelne Abweichungen (Auszug)\n\n" + "\n".join(detail_lines) + "\n", encoding="utf-8")
    _ = json
