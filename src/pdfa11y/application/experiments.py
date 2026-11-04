"""Experiment matrix: documents x pipelines x repeats -> comparable CSV/JSON + manifest.

Spec (YAML)::

    name: pilot-comparison
    dataset:
      manifest: fixtures/manifest.json   # ground truth + split labels
      split: pilot                       # pilot | eval (held-out) | all
      # or: files: [a.pdf, b.pdf]
    pipelines: [baseline, auto, hybrid, image_first]
    repeats: 1                           # >1 exposes variance of non-deterministic (AI) runs
    concurrency: 2
    options: {semantic_eval: false}
"""

from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field

from pdfa11y.ir.models import utcnow

ROW_FIELDS = ["experiment", "run_id", "document", "split", "pipeline", "repeat", "status", "route", "route_rule",
              "structure_adapter", "enrich_adapters", "requirements_pass", "requirements_fail", "requirements_warning",
              "requirements_not_tested", "requirements_unsupported", "structural_pass_rate", "verapdf_ran",
              "verapdf_failed_rules", "verapdf_failed_checks", "conformance_claimed", "gt_heading_f1",
              "gt_order_concordance", "semantic_score", "experimental_score", "critical_failures", "needs_review",
              "issues_error", "issues_warning", "duration_s", "ai_calls", "ai_input_tokens", "ai_output_tokens",
              "ai_cost_usd", "cache_hits", "error"]


class DatasetSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manifest: Optional[str] = None
    split: str = "all"
    files: list[str] = Field(default_factory=list)


class ExperimentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    description: str = ""
    dataset: DatasetSpec
    pipelines: list[str]
    repeats: int = 1
    concurrency: int = 2
    options: dict[str, Any] = Field(default_factory=dict)


def load_spec(path: Path) -> ExperimentSpec:
    return ExperimentSpec.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def _documents(spec: ExperimentSpec, base: Path) -> list[tuple[Path, str, Optional[dict]]]:
    out = []
    if spec.dataset.manifest:
        mpath = (base / spec.dataset.manifest).resolve()
        man = json.loads(mpath.read_text(encoding="utf-8"))
        for key, meta in sorted(man.items()):
            if spec.dataset.split != "all" and meta.get("split") != spec.dataset.split:
                continue
            gt = {k: meta[k] for k in ("headings", "lang", "lists", "tables", "figures") if k in meta}
            out.append((mpath.parent / key, meta.get("split", "?"), gt or None))
    for f in spec.dataset.files:
        out.append(((base / f).resolve(), "files", None))
    return out


def run_experiment(svc, spec_path: Path, out_dir: Optional[Path] = None) -> dict[str, Any]:
    from pdfa11y.application.services import code_version, environment_info
    from pdfa11y.pipeline.config import load_pipeline
    from pdfa11y.workers.worker import drain
    spec_path = Path(spec_path)
    spec = load_spec(spec_path)
    base = spec_path.parent
    docs = _documents(spec, Path.cwd() if not (base / (spec.dataset.manifest or "")).exists() else base)
    if not docs:
        raise ValueError("experiment dataset is empty")
    job = svc.create_job("experiment", {"spec": spec.model_dump(), "spec_file": str(spec_path)}, label=spec.name)
    plan = []
    for path, split, gt in docs:
        doc = svc.ingest(path)
        for p in spec.pipelines:
            for r in range(spec.repeats):
                opts = dict(spec.options)
                if gt:
                    opts["ground_truth"] = gt
                run = svc.create_run(job.id, doc.id, p, opts, repeat_index=r)
                plan.append((run.id, path.name, split, p, r))
    started = utcnow()
    drain(svc, concurrency=spec.concurrency)
    rows = []
    for rid, name, split, p, r in plan:
        rows.append(_row(svc, spec.name, rid, name, split, p, r))
    out_dir = Path(out_dir or (svc.settings.home / "experiments" / f"{spec.name}-{job.id}"))
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "runs.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=ROW_FIELDS)
        w.writeheader()
        for row in rows:
            w.writerow(row)
    summary = _summarise(rows)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    with open(out_dir / "summary.csv", "w", newline="", encoding="utf-8") as fh:
        keys = sorted({k for s in summary["by_pipeline"].values() for k in s})
        w = csv.DictWriter(fh, fieldnames=["pipeline", *keys])
        w.writeheader()
        for p, s in summary["by_pipeline"].items():
            w.writerow({"pipeline": p, **s})
    manifest = {"experiment": spec.name, "job_id": job.id, "spec": spec.model_dump(), "spec_file": str(spec_path),
                "started": started, "finished": utcnow(), "documents": [{"file": str(p), "split": s, "has_ground_truth": bool(g)}
                                                                         for p, s, g in docs],
                "pipelines": {p: load_pipeline(p).model_dump(mode="json") for p in spec.pipelines},
                "pipeline_hashes": {p: load_pipeline(p).config_hash() for p in spec.pipelines},
                "code": code_version(), "environment": environment_info(),
                "runs": [{"run_id": rid, "document": n, "pipeline": p, "repeat": r,
                          "manifest": str(svc.storage.run_dir(rid) / "manifest.json")} for rid, n, _, p, r in plan],
                "notes": ["Synthetic fixtures; results do not establish general benchmark performance.",
                          "Cached stage outputs are reported per stage (cache_hits column)."]}
    (out_dir / "experiment_manifest.json").write_text(json.dumps(manifest, indent=1, default=str), encoding="utf-8")
    return {"job_id": job.id, "out_dir": str(out_dir), "runs": len(rows), "summary": summary}


def _row(svc, exp: str, rid: str, name: str, split: str, p: str, r: int) -> dict[str, Any]:
    run = svc.get_run(rid)
    m = run["metrics"] or {}
    gt_f1 = gt_order = None
    rep_path = svc.storage.run_dir(rid) / "evaluation_report.json"
    if rep_path.exists():
        rep = json.loads(rep_path.read_text())
        for c in rep["checks"]:
            if c["check_id"] == "GT-headings":
                gt_f1 = c["measured"].get("f1")
                gt_order = c["measured"].get("order_concordance")
    ai = m.get("ai") or {}
    issues = m.get("issues") or {}
    return {"experiment": exp, "run_id": rid, "document": name, "split": split, "pipeline": p, "repeat": r,
            "status": run["status"], "route": (run["route"] or {}).get("pipeline"), "route_rule": (run["route"] or {}).get("rule"),
            "structure_adapter": next((s["adapter"] for s in run["stages"] if s["stage"] == "structure"), None),
            "enrich_adapters": "+".join(f"{s['adapter']}:{s['status']}" for s in run["stages"] if s["stage"] == "enrich"),
            "requirements_pass": m.get("requirements_pass"), "requirements_fail": m.get("requirements_fail"),
            "requirements_warning": m.get("requirements_warning"), "requirements_not_tested": m.get("requirements_not_tested"),
            "requirements_unsupported": m.get("requirements_unsupported"),
            "structural_pass_rate": m.get("structural_checks_pass_rate"), "verapdf_ran": m.get("verapdf_ran"),
            "verapdf_failed_rules": m.get("verapdf_failed_rules"), "verapdf_failed_checks": m.get("verapdf_failed_checks"),
            "conformance_claimed": m.get("conformance_claimed"), "gt_heading_f1": gt_f1, "gt_order_concordance": gt_order,
            "semantic_score": m.get("semantic_mean_score_0_3"), "experimental_score": m.get("experimental_wcag3_inspired_score"),
            "critical_failures": m.get("critical_failures"), "needs_review": m.get("needs_review_elements"),
            "issues_error": issues.get("error", 0) + issues.get("critical", 0), "issues_warning": issues.get("warning", 0),
            "duration_s": run["duration_s"], "ai_calls": ai.get("calls"), "ai_input_tokens": ai.get("input_tokens"),
            "ai_output_tokens": ai.get("output_tokens"), "ai_cost_usd": ai.get("estimated_cost_usd"),
            "cache_hits": sum(1 for s in run["stages"] if s["cache_hit"]), "error": (run["error"] or "")[:300]}


def _summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r["pipeline"], []).append(r)
    out: dict[str, Any] = {"by_pipeline": {}, "variance": {}}
    for p, rs in by.items():
        ok = [r for r in rs if r["status"] in ("succeeded", "partial")]

        def mean(key):
            vals = [r[key] for r in ok if isinstance(r[key], (int, float)) and not isinstance(r[key], bool)]
            return round(statistics.mean(vals), 4) if vals else None
        out["by_pipeline"][p] = {
            "runs": len(rs), "completed": len(ok),
            "unavailable": sum(r["status"] == "unavailable" for r in rs),
            "failed": sum(r["status"] == "failed" for r in rs),
            "conformance_claimed": sum(bool(r["conformance_claimed"]) for r in ok),
            "mean_requirements_pass": mean("requirements_pass"), "mean_requirements_fail": mean("requirements_fail"),
            "mean_structural_pass_rate": mean("structural_pass_rate"),
            "mean_verapdf_failed_rules": mean("verapdf_failed_rules"), "mean_gt_heading_f1": mean("gt_heading_f1"),
            "mean_gt_order_concordance": mean("gt_order_concordance"), "mean_semantic_score": mean("semantic_score"),
            "mean_experimental_score": mean("experimental_score"), "mean_duration_s": mean("duration_s"),
            "total_ai_cost_usd": round(sum(r["ai_cost_usd"] or 0 for r in rs), 6)}
    # variance across repeats per (document, pipeline)
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(f"{r['document']}|{r['pipeline']}", []).append(r)
    for k, rs in groups.items():
        if len(rs) > 1:
            vals = [r["experimental_score"] for r in rs if r["experimental_score"] is not None]
            out["variance"][k] = {"n": len(rs), "experimental_score": vals,
                                  "stdev": round(statistics.pstdev(vals), 4) if len(vals) > 1 else 0.0}
    return out
