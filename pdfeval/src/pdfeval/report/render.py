"""JSON-, HTML- und CSV-Ausgabe."""

from __future__ import annotations

import csv
import json
from importlib import resources
from pathlib import Path
from typing import Any, Optional

from jinja2 import Environment, select_autoescape

STATUS_LABEL = {"pass": "✓ bestanden", "fail": "✗ nicht bestanden", "not_applicable": "– nicht anwendbar",
                "inconclusive": "? nicht entscheidbar", "baseline_met": "Baseline erfüllt", "baseline_met_plus": "Baseline erfüllt (+)",
                "baseline_not_met": "Baseline nicht erfüllt", "baseline_incomplete": "Baseline unvollständig",
                "baseline_met_with_findings": "Baseline weitgehend erfüllt (Einzelmängel)",
                "integrity_failed": "Integrität verletzt"}
Q_LABEL = {"computed": "berechnet", "provisional": "vorläufig", "not_computable": "nicht berechenbar",
           "capped": "durch Deckel festgelegt (S übersprungen)"}


def _fmt(v: Optional[float]) -> str:
    return "–" if v is None else f"{v:.2f}"


def _pct(v: Optional[float]) -> str:
    return "–" if v is None else f"{v:.0%}"


def to_html(report: dict[str, Any]) -> str:
    env = Environment(autoescape=select_autoescape(["html", "j2"]))
    tpl = env.from_string(resources.files("pdfeval.report").joinpath("templates/report.html.j2").read_text(encoding="utf-8"))
    return tpl.render(r=_ns(report), fmt=_fmt, pct=_pct, status_label=lambda s: STATUS_LABEL.get(s, s),
                      q_label=lambda s: Q_LABEL.get(s, s))


class _NS(dict):
    __getattr__ = dict.get


def _ns(obj):
    if isinstance(obj, dict):
        return _NS({k: _ns(v) for k, v in obj.items()})
    if isinstance(obj, list):
        return [_ns(x) for x in obj]
    return obj


def write_outputs(report_model, out_dir: Path, stem: Optional[str] = None) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads(report_model.model_dump_json())
    stem = stem or Path(data["input"]["file"]).stem
    pj, ph = out_dir / f"{stem}.report.json", out_dir / f"{stem}.report.html"
    pj.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    ph.write_text(to_html(data), encoding="utf-8")
    return {"json": pj, "html": ph}


def batch_csv(reports: list[dict], path: Path) -> None:
    req_ids = [r["id"] for r in reports[0]["requirements"]] if reports else []
    cols = ["file", "sha256", "pages", "tagged", "Q", "T", "S", "q_status", "coverage_core", "coverage_supplemental",
            "conformance_status", "headline_status", "integrity", "standard", "verapdf_compliant", "verapdf_failed_rules",
            "verapdf_ua2_compliant", "verapdf_ua2_failed_rules",
            "semantic_status", "semantic_depth", "cost_usd"]
    for rid in req_ids:
        cols += [f"{rid}_status", f"{rid}_t", f"{rid}_s"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in reports:
            ua2 = r["validator"]["profiles"].get("ua2", {})
            std = r["validator"].get("standard") or "ua2"
            sp = r["validator"]["profiles"].get(std, {})
            row = {"file": r["input"]["file"], "sha256": r["input"]["sha256"], "pages": r["input"]["pages"], "tagged": r["input"]["tagged"],
                   "Q": r["scores"]["Q"], "T": r["scores"]["T"], "S": r["scores"]["S"], "q_status": r["scores"]["q_status"],
                   "coverage_core": r["scores"]["coverage"]["core"], "coverage_supplemental": r["scores"]["coverage"]["supplemental"],
                   "conformance_status": r["conformance_status"], "headline_status": r["headline_status"], "integrity": r["integrity"]["status"],
                   "standard": std, "verapdf_compliant": sp.get("compliant"), "verapdf_failed_rules": sp.get("failed_rules"),
                   "verapdf_ua2_compliant": ua2.get("compliant"), "verapdf_ua2_failed_rules": ua2.get("failed_rules"),
                   "semantic_status": r["semantic"]["status"], "semantic_depth": r["semantic"].get("depth", "deep"), "cost_usd": r["semantic"]["totals"]["cost_usd"]}
            for q in r["requirements"]:
                row[f"{q['id']}_status"] = q["status"]
                row[f"{q['id']}_t"] = q["t_score"]
                row[f"{q['id']}_s"] = q["s_score"]
            w.writerow(row)


def compare_reports(before: dict, after: dict) -> dict[str, Any]:
    rows = []
    bmap = {q["id"]: q for q in before["requirements"]}
    for q in after["requirements"]:
        b = bmap[q["id"]]

        def d(x, y):
            return None if x is None or y is None else round(y - x, 4)
        rows.append({"id": q["id"], "title": q["title_de"], "status_before": b["status"], "status_after": q["status"],
                     "t_before": b["t_score"], "t_after": q["t_score"], "t_delta": d(b["t_score"], q["t_score"]),
                     "s_before": b["s_score"], "s_after": q["s_score"], "s_delta": d(b["s_score"], q["s_score"]),
                     "changed": b["status"] != q["status"]})
    sc = {k: {"before": before["scores"][k], "after": after["scores"][k],
              "delta": None if before["scores"][k] is None or after["scores"][k] is None else round(after["scores"][k] - before["scores"][k], 4)}
          for k in ("Q", "T", "S")}
    return {"before": before["input"]["file"], "after": after["input"]["file"], "scores": sc,
            "conformance": {"before": before["conformance_status"], "after": after["conformance_status"]},
            "integrity": after["integrity"], "requirements": rows,
            "navigation": _nav_delta(before.get("navigation") or {}, after.get("navigation") or {}),
            "improved": [r["id"] for r in rows if r["status_before"] in ("fail", "inconclusive") and r["status_after"] == "pass"],
            "regressed": [r["id"] for r in rows if r["status_before"] != "fail" and r["status_after"] == "fail"],
            "now_inconclusive": [r["id"] for r in rows if r["status_before"] in ("pass", "not_applicable") and r["status_after"] == "inconclusive"],
            "still_failing": [r["id"] for r in rows if r["status_before"] == "fail" and r["status_after"] == "fail"]}


def _nav_delta(b: dict, a: dict) -> dict:
    out = {}
    for key in ("cross_references", "toc", "urls"):
        bb, aa = b.get(key) or {}, a.get(key) or {}
        out[key] = {"linked_before": bb.get("linked"), "linked_after": aa.get("linked"),
                    "of": aa.get("resolvable", aa.get("detected")), "correct_after": aa.get("correct_target")}
    out["linked_share"] = {"before": b.get("linked_share"), "after": a.get("linked_share")}
    return out


def compare_markdown(cmp: dict) -> str:
    lines = [f"# Vergleich vor/nach Remediation: {cmp['before']} → {cmp['after']}", "",
             "| Score | vorher | nachher | Δ |", "|---|---|---|---|"]
    for k, v in cmp["scores"].items():
        lines.append(f"| {k} | {_fmt(v['before'])} | {_fmt(v['after'])} | {_fmt(v['delta'])} |")
    lines += ["", f"Konformitätsstatus: {cmp['conformance']['before']} → {cmp['conformance']['after']}; Integrität: {cmp['integrity']['status']}",
              ""]
    nav = cmp.get("navigation") or {}
    if nav:
        names = {"cross_references": "Querverweise", "toc": "Inhaltsverzeichnis", "urls": "URLs/E-Mail"}
        lines += ["Navigationsprofil (informativ, nicht in T/S/Q):", "", "| Navigation | verlinkt vorher | verlinkt nachher | von | Ziel korrekt |",
                  "|---|---|---|---|---|"]
        for k, v in nav.items():
            if k in names:
                lines.append(f"| {names[k]} | {v['linked_before']} | {v['linked_after']} | {v['of']} | {v['correct_after'] if v['correct_after'] is not None else '–'} |")
        lines += [""]
    lines += ["| Anforderung | Status vorher | Status nachher | Δt | Δs |", "|---|---|---|---|---|"]
    for r in cmp["requirements"]:
        lines.append(f"| {r['id']} {r['title']} | {r['status_before']} | {r['status_after']} | {_fmt(r['t_delta'])} | {_fmt(r['s_delta'])} |")
    return "\n".join(lines) + "\n"
