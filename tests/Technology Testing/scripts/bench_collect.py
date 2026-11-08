"""Collect T6 (structure), T7 (alt text) and T8 (validation) metrics from the pipeline runs in $RUNS.

python3 bench_collect.py <RUNS>  ->  results/T6_structure.json, results/T7_alt_text.json, results/T8_validation.json
Only the standard library is needed.
"""

from __future__ import annotations

import collections
import json
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

RUNS = Path(sys.argv[1])
OUT = Path(__file__).resolve().parents[1] / "results"
SAMPLE = {"Informationen für Erstsemester": ("Erstsemester", [0, 7, 15, 23, 31]),
          "gesamtmitdb2518": ("gesamtmitdb2518", [0, 1, 2, 3])}
STRUCT_REQS = ["PER-06", "PER-07", "PER-08", "PER-09", "PER-10", "PER-11", "PER-12", "PER-13", "OPE-05", "OPE-06"]
ALT_RULES = ["PER-01-S1", "PER-02-S1", "PER-03-S1"]
WORD = re.compile(r"\w+", re.U)


def words(t):
    return [w.lower() for w in WORD.findall(t or "")]


def load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def verapdf_failed(rep) -> list[str]:
    out = []

    def walk(o):
        if isinstance(o, dict):
            for x in o.get("ruleSummaries", []) or []:
                if x.get("ruleStatus") == "FAILED":
                    out.append(f"{x.get('clause')}-{x.get('testNumber')}")
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(rep)
    return sorted(set(out))


def tree_order_words(ir, pages: list[int]) -> dict[int, list[str]]:
    """Words of the sample pages in the order of the written structure tree (depth-first)."""
    spans = {s["id"]: s for p in ir["pages"] for s in p["spans"]}
    els = ir["elements"]
    per_page: dict[int, list[str]] = collections.defaultdict(list)
    stack = [ir["root_id"]]
    seen = set()
    while stack:
        eid = stack.pop()
        if eid in seen or eid not in els:
            continue
        seen.add(eid)
        e = els[eid]
        if e["role"] == "Artifact":
            continue
        for c in e["content"]:
            if c["kind"] == "span" and c["ref_id"] in spans:
                s = spans[c["ref_id"]]
                if s["page"] in pages:
                    per_page[s["page"]].extend(words(s["text"]))
        stack.extend(reversed(e["children"]))
    return per_page


def main():
    ref = load(OUT / "T2_reference_ocr.json") or {}
    runs = [json.loads(line) for line in (OUT / "T6_T7_runs.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = []
    for r in runs:
        d = Path(r["out"])
        m = load(d / "manifest.json") or {}
        row = {k: r[k] for k in ("config", "pipeline", "model", "doc", "rc", "t_repair")}
        row["status"] = m.get("status")
        row["error"] = (m.get("error") or "")[:200] or None
        stages = m.get("stages") or []
        st = next((s for s in stages if s.get("stage") == "structure"), {})
        row["structure_stage"] = {"adapter": st.get("adapter"), "status": st.get("status"), "s": st.get("duration_s"),
                                  "summary": (st.get("summary") or "")[:200]}
        alt = next((s for s in stages if s.get("adapter") == "genai_alt_text"), None)
        row["alt_stage"] = {"status": alt.get("status"), "s": alt.get("duration_s"), "summary": (alt.get("summary") or "")[:200]} if alt else None
        ai = (m.get("metrics") or {}).get("ai") or {}
        row["ai_calls"] = ai.get("calls")
        row["credits_docs"] = ai.get("unigpt_credits")
        row["credits_header"] = ai.get("unigpt_reported_cost")
        vr = load(d / "verapdf_report.json")
        row["verapdf_failed_rules"] = verapdf_failed(vr) if vr else None
        row["verapdf_compliant"] = (m.get("metrics") or {}).get("verapdf_compliant")
        row["pdfua_identifier"] = bool((m.get("conformance_claim") or {}).get("claimed"))
        ir = load(d / "ir.json")
        if ir:
            roles = collections.Counter(e["role"] for e in ir["elements"].values())
            row["roles"] = {k: roles.get(k, 0) for k in ("H1", "H2", "H3", "H4", "H5", "H6", "P", "L", "LI", "Table", "TR",
                                                       "Figure", "Caption", "TOC", "TOCI", "Link", "Artifact")}
            figs = [e for e in ir["elements"].values() if e["role"] == "Figure"]
            row["figures"] = len(figs)
            row["figures_with_alt"] = sum(1 for e in figs if (e.get("alt") or "").strip())
            row["alt_sources"] = dict(collections.Counter((e.get("attributes") or {}).get("alt_source", "none") for e in figs))
            key, pages = SAMPLE[r["doc"]]
            tw = tree_order_words(ir, pages)
            sims = []
            for pi in pages:
                rw = words(ref.get(f"{key}#{pi}", ""))
                if rw and tw.get(pi):
                    sims.append(SequenceMatcher(None, tw[pi][:4000], rw[:4000], autojunk=False).ratio())
            row["reading_order_similarity"] = round(sum(sims) / len(sims), 4) if sims else None
        ev = load(d / "pdfeval" / "remediated.report.json")
        if ev:
            row["T"] = ev["scores"]["T"]
            row["integrity"] = ev["integrity"]["status"]
            row["standard"] = ev["validator"].get("standard")
            row["struct_reqs"] = {q["id"]: q["status"] for q in ev["requirements"] if q["id"] in STRUCT_REQS}
            row["struct_pass_share"] = round(sum(v == "pass" for v in row["struct_reqs"].values()) /
                                             max(1, sum(v in ("pass", "fail") for v in row["struct_reqs"].values())), 4)
            row["verapdf_runtime_s"] = {k: v.get("duration_s") for k, v in ev["validator"]["profiles"].items()}
            row["pdfeval_det_fail_reqs"] = sorted(q["id"] for q in ev["requirements"] if q["status"] == "fail")
        sem = load(d / "pdfeval_semantic" / "remediated.report.json")
        if sem:
            rules = {ru["rule_id"]: ru for q in sem["requirements"] for ru in q["rules"]}
            row["alt_rules"] = {rid: {"status": rules[rid]["status"], "score": rules[rid]["score"]} for rid in ALT_RULES if rid in rules}
            sc = [v["score"] for v in row["alt_rules"].values() if v["score"] is not None]
            row["alt_score_mean"] = round(sum(sc) / len(sc), 4) if sc else None
            t = sem["semantic"]["totals"]
            row["eval_credits"] = max(t.get("credits") or 0, t.get("unigpt_reported_cost") or 0)
            row["S"] = sem["scores"]["S"]
        rows.append(row)
    struct = [r for r in rows if r["config"].startswith("S")]
    alt = [r for r in rows if r["config"].startswith("A") or r["config"] == "S2_rule_based"]
    (OUT / "T6_structure.json").write_text(json.dumps(struct, indent=1, ensure_ascii=False), encoding="utf-8")
    (OUT / "T7_alt_text.json").write_text(json.dumps(alt, indent=1, ensure_ascii=False), encoding="utf-8")
    val = [{"config": r["config"], "doc": r["doc"], "verapdf_failed_rules": r.get("verapdf_failed_rules"),
            "pdfeval_det_fail_reqs": r.get("pdfeval_det_fail_reqs"), "verapdf_runtime_s": r.get("verapdf_runtime_s")}
           for r in rows if r.get("verapdf_failed_rules") is not None]
    (OUT / "T8_validation.json").write_text(json.dumps(val, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(rows)} runs -> T6 {len(struct)}, T7 {len(alt)}, T8 {len(val)}")


if __name__ == "__main__":
    main()
