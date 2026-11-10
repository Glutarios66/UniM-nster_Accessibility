"""Nachtrag 2026-11-08: image_first (VLM-Seitenanalyse) mit vier VLMs gegen Baseline und Hybrid.

uv run --with scipy --with pyyaml python vision_analysis.py
Liest var/bench/runs/{fb_baseline,fh_hybrid,v_*}/<doc>/ (Läufe + eval/ + reference.json), schreibt results/vision.json
und druckt die Tabellen. Nur Dokumente, für die alle Konfigurationen vorliegen, gehen in die Mittelwerte ein.

Kosten: Anthropic aus dem Lauf (Preistabelle in anthropic_provider.py). OpenAI und Gemini melden keine Kosten; sie
werden aus den Tokens mit Listenpreisen aus Drittquellen geschätzt (PRICES_EST, Stand 2026-11-08, nicht von den
Anbietern selbst bestätigt). uniGPT: Credits laut uniGPT.
"""
from __future__ import annotations

import json, statistics as st
from pathlib import Path

from analyze import RUNS, HERE, load, row

CONFIGS = ["fb_baseline", "fh_hybrid", "v_gemma", "v_openai", "v_anthropic", "v_gemini"]
# Configurations whose VLM answered for fewer than this share of pages are reported separately, not in the means
# (v_gemini on 2026-11-08: free-tier quota, HTTP 429 on 100 of 112 pages, rule fallback instead).
MIN_VLM_PAGE_SHARE = 0.95
MODEL = {"fb_baseline": "– (rules)", "fh_hybrid": "gemma-4-31B-it (uniGPT)", "v_gemma": "gemma-4-31B-it (uniGPT)",
         "v_openai": "gpt-5.5", "v_anthropic": "claude-opus-5-5", "v_gemini": "gemini-3.5-flash"}
# USD per 1M tokens (input, output); third-party price lists, see docs/technology-benchmark.md section 13
PRICES_EST = {"v_openai": (5.0, 30.0), "v_gemini": (1.5, 9.0)}
DOCS = ["beispiel", "titel", "ueberschriften", "gpt", "db2518", "isced", "db2516", "db2522", "wissen", "plagiate",
        "erstsemester"]


def struct_stats(rd: Path) -> dict:
    man = load(rd / "manifest.json") or {}
    st_ = [s for s in man.get("stages") or [] if s["stage"] == "structure"]
    c = (st_[0].get("counts") or {}) if st_ else {}
    ai = (man.get("metrics") or {}).get("ai") or {}
    ir = load(rd / "ir.json") or {}
    roles = {}
    for e in (ir.get("elements") or {}).values():
        roles[e["role"]] = roles.get(e["role"], 0) + 1
    return {"regions": c.get("regions"), "aligned": c.get("aligned"), "rejected": c.get("rejected_unaligned"),
            "unclaimed_lines": c.get("lines_unclaimed"), "fallback_pages": c.get("pages_fallback_rules"),
            "tables_from_rules": c.get("tables_from_rules"), "tok_in": ai.get("input_tokens") or 0,
            "tok_out": ai.get("output_tokens") or 0, "usd_reported": ai.get("estimated_cost_usd") or 0,
            "tables": roles.get("Table", 0), "figures": roles.get("Figure", 0),
            "headings": sum(v for k, v in roles.items() if k.startswith("H") and k[1:].isdigit()),
            "h1": roles.get("H1", 0), "toc": roles.get("TOC", 0), "pages": c.get("pages"),
            "vlm_pages_ok": (c.get("pages") or 0) - (c.get("pages_fallback_rules") or 0) if c.get("pages") else None}


def main() -> None:
    rows = {}
    for cfg in CONFIGS:
        for doc in DOCS:
            rd = RUNS / cfg / doc
            if not (rd / "run.json").exists():
                continue
            r = row(rd)
            r.update(struct_stats(rd))
            ref = load(rd / "reference.json")
            if ref:
                r.update(ref_order=ref.get("order"), ref_role_f1=ref.get("role_macro_f1"), ref_heading_f1=ref.get("heading_f1"))
            if cfg in PRICES_EST:
                pi, po = PRICES_EST[cfg]
                r["usd"] = round(r["tok_in"] / 1e6 * pi + r["tok_out"] / 1e6 * po, 4)
                r["usd_source"] = "estimate (list price, third party)"
            else:
                r["usd"] = r["usd_reported"]
                r["usd_source"] = "reported" if cfg == "v_anthropic" else "–"
            rows[(cfg, doc)] = r
    def vlm_share(cfg):
        rs = [r for (c, _), r in rows.items() if c == cfg and r.get("pages")]
        return sum(r["vlm_pages_ok"] for r in rs) / max(1, sum(r["pages"] for r in rs)) if rs else None
    shares = {c: vlm_share(c) for c in CONFIGS if c.startswith("v_")}
    excluded = {c: round(v, 3) for c, v in shares.items() if v is not None and v < MIN_VLM_PAGE_SHARE}
    main_cfgs = [c for c in CONFIGS if c not in excluded]
    complete = [d for d in DOCS if all((c, d) in rows for c in main_cfgs)]
    summary = {}
    for cfg in main_cfgs:
        rs = [rows[(cfg, d)] for d in complete]
        if not rs:
            continue
        refs = [r for r in rs if r.get("ref_order") is not None]
        mean = lambda k, xs=rs: round(st.mean([x[k] for x in xs if x.get(k) is not None]), 4) if any(x.get(k) is not None for x in xs) else None
        summary[cfg] = {
            "model": MODEL[cfg], "docs": len(rs), "runs_ok": sum(1 for r in rs if r.get("ok")),
            "compliant": sum(1 for r in rs if r.get("compliant")), "vera_rules": mean("vera_rules"), "T": mean("T"),
            "ref_docs": len(refs), "ref_order": mean("ref_order", refs), "ref_role_f1": mean("ref_role_f1", refs),
            "ref_heading_f1": mean("ref_heading_f1", refs), "median_wall_s": round(st.median([r["wall_s"] for r in rs]), 1),
            "sum_wall_s": round(sum(r["wall_s"] for r in rs), 1), "tok_in": sum(r["tok_in"] for r in rs),
            "tok_out": sum(r["tok_out"] for r in rs), "usd": round(sum(r["usd"] or 0 for r in rs), 3),
            "credits": round(sum(r.get("credits") or 0 for r in rs), 4),
            "aligned_share": (round(sum(r["aligned"] or 0 for r in rs) / max(1, sum(r["regions"] or 0 for r in rs)), 3)
                              if cfg.startswith("v_") else None),
            "unclaimed_lines": sum(r["unclaimed_lines"] or 0 for r in rs) if cfg.startswith("v_") else None,
            "fallback_pages": sum(r["fallback_pages"] or 0 for r in rs) if cfg.startswith("v_") else None,
            "tables": sum(r["tables"] for r in rs), "figures": sum(r["figures"] for r in rs),
            "headings": sum(r["headings"] for r in rs), "h1": sum(r["h1"] for r in rs), "toc": sum(r["toc"] for r in rs),
        }
    for cfg in main_cfgs:
        if cfg in summary and cfg.startswith("v_"):
            summary[cfg]["vlm_page_share"] = round(shares[cfg], 3)
    # Excluded configs: only documents whose pages all had a VLM answer, compared with the others on those documents
    partial = {}
    for cfg in excluded:
        full = [d for d in DOCS if (cfg, d) in rows and rows[(cfg, d)].get("vlm_pages_ok") == rows[(cfg, d)].get("pages")]
        partial[cfg] = {"vlm_page_share": excluded[cfg], "full_vlm_docs": full,
                        "per_doc": {d: {c: {k: rows[(c, d)].get(k) for k in ("T", "vera_rules", "compliant", "ref_order",
                                                                              "ref_role_f1", "ref_heading_f1", "aligned",
                                                                              "regions", "tok_in", "tok_out", "usd")}
                                        for c in CONFIGS if (c, d) in rows} for d in full},
                        "pages": {d: f"{rows[(cfg, d)].get('vlm_pages_ok')}/{rows[(cfg, d)].get('pages')}" for d in DOCS
                                  if (cfg, d) in rows}}
    out = {"complete_docs": complete, "summary": summary, "excluded_low_vlm_coverage": partial,
           "per_doc": {f"{c}/{d}": rows[(c, d)] for (c, d) in rows}}
    (HERE / "results" / "vision.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str))
    print("complete docs:", complete)
    keys = ["model", "runs_ok", "compliant", "vera_rules", "T", "ref_order", "ref_role_f1", "ref_heading_f1",
            "median_wall_s", "usd", "credits", "aligned_share", "unclaimed_lines", "fallback_pages", "tables", "figures",
            "headings", "h1", "toc"]
    print("| config | " + " | ".join(keys) + " |")
    for cfg, s in summary.items():
        print(f"| {cfg} | " + " | ".join(str(s.get(k)) for k in keys) + " |")
    print()
    print("| doc | " + " | ".join(main_cfgs) + " |  (T / veraPDF rules / ref order)")
    for d in complete:
        cells = []
        for c in main_cfgs:
            r = rows[(c, d)]
            cells.append(f"{r.get('T')} / {r.get('vera_rules')} / {r.get('ref_order') if r.get('ref_order') is not None else '–'}")
        print(f"| {d} | " + " | ".join(cells) + " |")
    for cfg, info in partial.items():
        print(f"\nEXCLUDED {cfg}: VLM page share {info['vlm_page_share']}; pages {info['pages']}")
        for d, per in info["per_doc"].items():
            for c, v in per.items():
                print(f"  {d:14} {c:12} {v}")


if __name__ == "__main__":
    main()
