"""Regression check 2026-11-11: same code with (on) and without (off) the changes of 2026-11-10/11.

Changes under test: TOC from linked entries with the page number first (rule_based), slug-hyphen URLs
(navigation_links), vector logo candidates confirmed by the VLM (llm_refine + genai_alt_text, hybrid only).

uv run --with scipy --with pyyaml python regress_analysis.py   (after run_matrix.py regress and eval_matrix.py --only '^x')
uv run --with scipy --with pyyaml python regress_analysis.py --set tables   (D31, 2026-11-12: run_matrix.py
    regress_tables, eval_matrix.py --only '^tt'; hybrid without/with genai_tables; results/regress_tables.json)
Writes results/regress.json. baseline pairs are deterministic: every difference comes from the changes. hybrid pairs
also differ by LLM/VLM variance (one run each); the analysis therefore lists the differences per document.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from analyze import HERE, RUNS, load, row

SETS = {"brochure": ({"baseline": ("xb_off", "xb_on"), "hybrid": ("xh_off", "xh_on")}, "regress.json"),
        "tables": ({"hybrid": ("tt_off", "tt_on")}, "regress_tables.json")}


def roles(rd: Path) -> dict:
    ir = load(rd / "ir.json") or {}
    c: dict = {}
    for e in (ir.get("elements") or {}).values():
        c[e["role"]] = c.get(e["role"], 0) + 1
    man = load(rd / "manifest.json") or {}
    dec = man.get("decisions") or []
    alt = [s for s in man.get("stages") or [] if s["adapter"] == "genai_alt_text"]
    ac = (alt[0].get("counts") or {}) if alt else {}
    return {"TOC": c.get("TOC", 0), "TOCI": c.get("TOCI", 0), "Figure": c.get("Figure", 0), "Link": c.get("Link", 0),
            "Table": c.get("Table", 0), "TH": c.get("TH", 0), "TD": c.get("TD", 0),
            **{f"tables_{k}": sum(1 for d in dec if d["rule"] == f"genai.table.{k}")
               for k in ("accepted", "replaced", "rejected", "confirmed")},
            "logo_confirmed": ac.get("candidates_confirmed", 0),
            "logo_rejected": sum(1 for d in dec if d["rule"] == "genai.logo_candidate.reject"),
            "toc_links_retargeted": sum(1 for d in dec if d["rule"] == "writer.toc_link.retarget")}


def budget_limited(rd: Path) -> bool:
    ir = load(rd / "ir.json") or {}
    return any(str(i.get("code", "")).endswith("genai_budget_reached") for i in ir.get("issues") or [])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="brochure", choices=sorted(SETS))
    pairs, outname = SETS[ap.parse_args().set]
    out: dict = {}
    for group, (off, on) in pairs.items():
        docs = sorted(p.name for p in (RUNS / on).iterdir() if (p / "run.json").exists()) if (RUNS / on).exists() else []
        rows = []
        for d in docs:
            a, b = RUNS / off / d, RUNS / on / d
            if not (a / "run.json").exists():
                continue
            ra, rb = row(a), row(b)
            ref_a, ref_b = load(a / "reference.json") or {}, load(b / "reference.json") or {}
            rows.append({"doc": d, "off": {**{k: ra.get(k) for k in ("ok", "compliant", "vera_rules", "T")},
                                           "ref_order": ref_a.get("order"), "ref_role_f1": ref_a.get("role_macro_f1"),
                                           **roles(a)},
                         "on": {**{k: rb.get(k) for k in ("ok", "compliant", "vera_rules", "T")},
                                "ref_order": ref_b.get("order"), "ref_role_f1": ref_b.get("role_macro_f1"), **roles(b)}})
        for r in rows:  # a run whose AI budget ran out is not comparable (it skipped GenAI work)
            r["budget_limited"] = [k for k, d in (("off", RUNS / off / r["doc"]), ("on", RUNS / on / r["doc"]))
                                   if budget_limited(d)]
        excluded = [r["doc"] for r in rows if r["budget_limited"]]
        rows_cmp = [r for r in rows if not r["budget_limited"]]
        worse = [r["doc"] for r in rows_cmp if (r["off"]["compliant"] and not r["on"]["compliant"])
                 or ((r["on"]["vera_rules"] or 0) > (r["off"]["vera_rules"] or 0))
                 or ((r["off"]["T"] or 0) - (r["on"]["T"] or 0) > 0.005)]
        out[group] = {"docs": len(rows), "comparable": len(rows_cmp), "budget_limited": excluded,
                      "worse_on_rules_or_T": worse, "rows": rows}
        print(f"== {group}: {len(rows)} documents, {len(rows_cmp)} comparable (budget-limited: {excluded}); "
              f"worse (compliance, veraPDF rules or T -0.005): {worse}")
        for r in rows:
            o, n = r["off"], r["on"]
            diff = {k: (o[k], n[k]) for k in o if o[k] != n[k]}
            print(f"  {r['doc']:15} {diff if diff else 'identical'}")
    (HERE / "results" / outname).write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
