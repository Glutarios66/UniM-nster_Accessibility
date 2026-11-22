"""Application services: the single core used by CLI, REST API and workers."""

from __future__ import annotations

import hashlib
import json
import logging
import platform
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any, Optional

import pikepdf
from sqlalchemy import select

from pdfa11y import __version__
from pdfa11y.adapters.ai.gateway import AIGateway, provider_status
from pdfa11y.adapters.validation.evaluation import aggregate
from pdfa11y.infrastructure.capabilities import capabilities_report
from pdfa11y.infrastructure.db import Artifact, Database, Document, Job, Run, StageRun, now
from pdfa11y.infrastructure.settings import Settings, get_settings
from pdfa11y.infrastructure.storage import LocalStorage, safe_filename, sha256_file
from pdfa11y.ir.io import load_ir
from pdfa11y.pipeline.config import PipelineConfig, load_pipeline
from pdfa11y.pipeline.context import StageContext
from pdfa11y.pipeline.engine import Engine
from pdfa11y.pipeline.registry import validate_pipeline
from pdfa11y.ports.stage import STAGE_ORDER, Stage

log = logging.getLogger("pdfa11y.service")

MEDIA = {".pdf": "application/pdf", ".json": "application/json", ".csv": "text/csv", ".log": "text/plain",
         ".txt": "text/plain"}
KEY_PACKAGES = ["pikepdf", "pdfminer.six", "pdfplumber", "pypdfium2", "pydantic", "fastapi", "sqlalchemy", "anthropic",
                "httpx", "pillow", "pyyaml"]


class InputError(ValueError):
    pass


def _id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def code_version() -> dict[str, Any]:
    pkg = Path(__file__).resolve().parents[1]
    h = hashlib.sha256()
    for p in sorted(pkg.rglob("*")):
        if p.suffix in (".py", ".yaml") and "__pycache__" not in p.parts:
            h.update(p.relative_to(pkg).as_posix().encode())
            h.update(p.read_bytes())
    commit = None
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=pkg, capture_output=True, text=True, timeout=5)
        commit = r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        pass
    return {"package_version": __version__, "source_tree_sha256": h.hexdigest()[:20], "git_commit": commit}


def environment_info() -> dict[str, Any]:
    deps = {}
    for p in KEY_PACKAGES:
        try:
            deps[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            deps[p] = None
    caps = capabilities_report()
    return {"python": sys.version.split()[0], "platform": platform.platform(), "machine": platform.machine(),
            "dependencies": deps,
            "external_tools": {"verapdf": caps["verapdf"]["version"], "tesseract": caps["tesseract"]["version"]},
            "verapdf_profiles": sorted(caps["verapdf"]["info"].get("profiles", {}))}


@dataclass
class RunSummary:
    run_id: str
    status: str
    pipeline: str
    run_dir: Path
    output_pdf: Optional[Path]
    metrics: dict[str, Any]
    route: Optional[dict[str, Any]]
    error: Optional[str]


class Service:
    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self.settings.home.mkdir(parents=True, exist_ok=True)
        self.db = Database(self.settings.database_url)
        self.storage = LocalStorage(self.settings.storage_dir)

    # ------------------------------------------------------------------ ingest
    def ingest(self, path: Path, filename: Optional[str] = None) -> Document:
        path = Path(path)
        if not path.is_file():
            raise InputError(f"file not found: {path}")
        size = path.stat().st_size
        if size > self.settings.max_upload_mb * 1024 * 1024:
            raise InputError(f"file exceeds {self.settings.max_upload_mb} MB")
        with open(path, "rb") as fh:
            if b"%PDF-" not in fh.read(1024):
                raise InputError("not a PDF file (missing %PDF- header)")
        try:
            with pikepdf.open(path) as pdf:
                pages = len(pdf.pages)
                version = str(pdf.pdf_version)
        except pikepdf.PasswordError as exc:
            raise InputError("encrypted PDF requires a password; not supported") from exc
        except pikepdf.PdfError as exc:
            raise InputError(f"unreadable PDF: {exc}") from exc
        if pages > self.settings.max_pages:
            raise InputError(f"document has {pages} pages; limit is {self.settings.max_pages}")
        if pages == 0:
            raise InputError("document has no pages")
        sha, stored = self.storage.put_source(path)
        with self.db.session() as s:
            doc = s.scalar(select(Document).where(Document.sha256 == sha))
            if doc is None:
                doc = Document(id=f"doc-{sha[:12]}", sha256=sha, filename=safe_filename(filename or path.name),
                               size_bytes=size, page_count=pages, pdf_version=version, storage_path=str(stored))
                s.add(doc)
                s.commit()
            return doc

    def set_run_option(self, run_id: str, name: str, value: Any) -> None:
        with self.db.session() as s:
            run = s.get(Run, run_id)
            if run is not None:
                run.options = {**(run.options or {}), name: value}
                s.commit()

    # ------------------------------------------------------------------ jobs/runs
    def create_job(self, kind: str, params: dict[str, Any], label: Optional[str] = None) -> Job:
        with self.db.session() as s:
            job = Job(id=_id("job"), kind=kind, params=params, label=label)
            s.add(job)
            s.commit()
            return job

    def create_run(self, job_id: str, document_id: str, pipeline: str, options: Optional[dict] = None,
                   rerun_of: Optional[str] = None, from_stage: Optional[str] = None, repeat_index: int = 0) -> Run:
        cfg = self.resolve_pipeline(pipeline, options or {})
        errors = [i for i in validate_pipeline(cfg, check_capabilities=False) if i.level == "error"]
        if errors:
            raise InputError(f"invalid pipeline '{pipeline}': " + "; ".join(e.message for e in errors))
        with self.db.session() as s:
            run = Run(id=_id("run"), job_id=job_id, document_id=document_id, pipeline=pipeline,
                      pipeline_hash=cfg.config_hash(), options=options or {}, rerun_of=rerun_of, from_stage=from_stage,
                      repeat_index=repeat_index)
            s.add(run)
            s.commit()
            return run

    def resolve_pipeline(self, pipeline: str, options: dict[str, Any]) -> PipelineConfig:
        cfg = load_pipeline(pipeline)
        steps = list(cfg.steps)
        if options.get("validation_profile"):
            for st in steps:
                if st.adapter == "verapdf":
                    st.params = {**st.params, "profile": options["validation_profile"]}
        if options.get("no_conformance_claim"):
            steps = [s for s in steps if s.adapter != "conformance_gate"]
        if options.get("no_ocr"):
            steps = [s.model_copy(update={"adapter": "none", "fallback": [], "params": {}})
                     if s.stage == Stage.TEXT_RECOVERY else s for s in steps]
        return cfg.model_copy(update={"steps": steps})

    # ------------------------------------------------------------------ execution
    def execute_run(self, run_id: str) -> RunSummary:
        with self.db.session() as s:
            run = s.get(Run, run_id)
            if run is None:
                raise KeyError(run_id)
            doc = s.get(Document, run.document_id)
            run.status = "running"
            run.started = run.started or now()
            s.commit()
            opts = dict(run.options or {})
            pipeline, rerun_of, from_stage = run.pipeline, run.rerun_of, run.from_stage
            src = Path(doc.storage_path)
            # D70: the REST API records the name of the submitting key's own upload; the stored name is the first
            # uploader's (documents are shared by content)
            original_name = opts.get("source_filename") or doc.filename
        run_dir = self.storage.run_dir(run_id)
        cfg = self.resolve_pipeline(pipeline, opts)
        (run_dir / "pipeline.yaml").write_text(json.dumps(cfg.model_dump(mode="json"), indent=1), encoding="utf-8")
        settings = self.settings
        if opts.get("deny_external_ai"):  # set by the REST API for keys without AI permission
            import dataclasses
            settings = dataclasses.replace(settings, allow_external_ai=False)
        ctx = StageContext(run_id=run_id, work_dir=run_dir, source_pdf=src, settings=settings,
                           ai=AIGateway(allow_external=settings.allow_external_ai))
        ctx.shared["source_filename"] = original_name
        if opts.get("ground_truth"):
            ctx.shared["ground_truth"] = opts["ground_truth"]
        start_ir = None
        start_after = None
        if rerun_of and from_stage:
            start_ir, start_after = self._rerun_inputs(rerun_of, from_stage, opts.get("ir_override"), ctx)
        engine = Engine(cache_dir=self.settings.cache_dir if not opts.get("no_cache") else None)
        log.info("run %s: pipeline=%s document=%s", run_id, pipeline, src.name)
        outcome = engine.run(cfg, ctx, start_ir=start_ir, start_after=start_after)
        # evaluation report (separate from generation; built from validate-stage outputs)
        methods = dict(ctx.shared.get("methods", {}))
        from pdfa11y.adapters.validation.checks import CheckResult, CheckStatus
        not_run_reqs = {"verapdf": ["ROB-05"], "ground_truth": [], "structural_checks": ["ROB-03"]}
        for rec in outcome.stages:
            if rec.stage == "validate" and rec.status in ("unavailable", "failed"):
                methods[rec.adapter] = {"ran": False, "reason": rec.error or rec.summary}
                ctx.shared.setdefault("checks", []).append(CheckResult(
                    check_id="V00" if rec.adapter == "verapdf" else f"{rec.adapter}-not-run",
                    title=f"{rec.adapter} validation", requirement_ids=not_run_reqs.get(rec.adapter, []),
                    method=f"{rec.adapter}:not_run", status=CheckStatus.NOT_RUN, failure_kind="validator_unavailable",
                    evidence=[rec.error or rec.summary or "unavailable"], confidence=0.0))
        timing = {f"{r.index:02d}_{r.stage}_{r.adapter}": r.duration_s for r in outcome.stages}
        report = None
        if ctx.shared.get("checks") is not None or methods:
            target = ctx.output_pdf or ctx.working_pdf
            report = aggregate(str(target.name), ctx.shared.get("checks", []), methods,
                               pdf_sha256=sha256_file(target), conformance_claim=ctx.shared.get("conformance_claim"),
                               timing=timing)
            (run_dir / "evaluation_report.json").write_text(report.model_dump_json(indent=1), encoding="utf-8")
            outcome.artifacts["evaluation_report"] = str(run_dir / "evaluation_report.json")
        # D40: independent deterministic evaluation (pdfeval, no GenAI) of the result after every run
        pdfeval_summary: dict[str, Any] = {"ran": False, "reason": "disabled (PDFA11Y_PDFEVAL=off or option pdfeval=false)"}
        if settings.pdfeval_enabled and opts.get("pdfeval", True):
            from pdfa11y.adapters.validation.pdfeval_runner import run_pdfeval
            target = outcome.output_pdf if outcome.output_pdf and Path(outcome.output_pdf).exists() else None
            if target is None and cfg.name == "evaluate":
                target, original = src, None  # the evaluate pipeline judges the input itself
            else:
                original = src
            if target is None:
                pdfeval_summary = {"ran": False, "reason": "no output PDF"}
            else:
                pdfeval_summary = run_pdfeval(Path(target), original, run_dir / "pdfeval", settings.pdfeval_timeout_s)
                if pdfeval_summary.get("report"):
                    outcome.artifacts["pdfeval_report"] = pdfeval_summary.pop("report")
                if pdfeval_summary.get("report_html"):
                    outcome.artifacts["pdfeval_report_html"] = pdfeval_summary.pop("report_html")
            log.info("run %s: pdfeval %s", run_id, f"T={pdfeval_summary.get('T')}" if pdfeval_summary.get("ran")
                     else f"not run ({pdfeval_summary.get('reason')})")
        ai_totals = ctx.ai.totals() if ctx.ai else {}
        (run_dir / "ai_calls.json").write_text(json.dumps(ctx.ai.ledger if ctx.ai else [], indent=1, default=str),
                                               encoding="utf-8")
        outcome.artifacts["ai_calls"] = str(run_dir / "ai_calls.json")
        metrics = dict(report.metrics if report else {})
        import resource
        ru = resource.getrusage(resource.RUSAGE_SELF)
        peak = ru.ru_maxrss / (1024 * 1024) if sys.platform == "darwin" else ru.ru_maxrss / 1024  # bytes on macOS, KiB on Linux
        metrics.update({"run_duration_s": outcome.duration_s, "ai": ai_totals,
                        "resources": {"peak_rss_mb": round(peak, 1), "cpu_user_s": round(ru.ru_utime, 2),
                                      "cpu_system_s": round(ru.ru_stime, 2),
                                      "note": "process-level (worker subprocess per run; CLI process includes CLI overhead)"},
                        "issues": _issue_counts(outcome.ir), "stage_status": {r.adapter: r.status for r in outcome.stages},
                        "decisions": len(outcome.ir.decisions) if outcome.ir else 0,
                        "needs_review_elements": sum(1 for e in outcome.ir.elements.values() if e.needs_review)
                        if outcome.ir else 0,
                        "conformance_claimed": bool((ctx.shared.get("conformance_claim") or {}).get("claimed")),
                        "pdfeval": pdfeval_summary})
        manifest = {
            "run_id": run_id, "pipeline": pipeline, "pipeline_hash": cfg.config_hash(), "status": outcome.status,
            "error": outcome.error, "source": {"filename": original_name, "sha256": doc.sha256, "pages": doc.page_count},
            "output_pdf_sha256": sha256_file(outcome.output_pdf) if outcome.output_pdf else None,
            "rerun_of": rerun_of, "from_stage": from_stage, "options": {k: v for k, v in opts.items() if k != "ir_override"},
            "route": outcome.route, "stages": outcome.stage_dicts(), "metrics": metrics,
            "decisions": [d.model_dump() for d in outcome.ir.decisions] if outcome.ir else [],
            "conformance_claim": ctx.shared.get("conformance_claim"),
            "ai": {"totals": ai_totals, "roles": {r: provider_status(r) for r in ("llm", "vlm")},
                   "external_transmission_allowed": self.settings.allow_external_ai},
            "code": code_version(), "environment": environment_info(), "artifacts": outcome.artifacts,
        }
        (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str), encoding="utf-8")
        outcome.artifacts["manifest"] = str(run_dir / "manifest.json")
        from pdfa11y.pipeline.execution_report import build_execution_report
        (run_dir / "execution_report.json").write_text(json.dumps(build_execution_report(manifest), indent=1, default=str),
                                                       encoding="utf-8")
        outcome.artifacts["execution_report"] = str(run_dir / "execution_report.json")
        if outcome.output_pdf:
            outcome.artifacts["output_pdf"] = str(outcome.output_pdf)
        self._persist(run_id, outcome, metrics, run_dir)
        return RunSummary(run_id, outcome.status, pipeline, run_dir, outcome.output_pdf, metrics, outcome.route,
                          outcome.error)

    def _rerun_inputs(self, prev_run: str, from_stage: str, ir_override: Optional[str], ctx: StageContext):
        """Load the IR snapshot after ``from_stage`` (or a user-edited IR) from a previous run."""
        stage = Stage(from_stage)
        prev_dir = self.storage.run_dir(prev_run)
        snaps = sorted((prev_dir / "snapshots").glob("*.json"))
        chosen = None
        for p in snaps:
            rest = p.stem.split("_", 1)[1] if "_" in p.stem else ""  # "01_text_recovery_paddleocr" -> stage text_recovery
            st = next((s for s in STAGE_ORDER if rest.startswith(s.value + "_")), None)
            if st is not None and STAGE_ORDER.index(st) <= STAGE_ORDER.index(stage):
                chosen = p
        if ir_override:
            chosen = Path(ir_override)
        if chosen is None:
            raise InputError(f"run {prev_run} has no snapshot at or before stage '{from_stage}'")
        ir = load_ir(chosen)
        wp = ir.stage_state.get("working_pdf")
        if wp and Path(wp).exists() and Path(wp) != ctx.source_pdf:
            dst = ctx.path("working.pdf")
            shutil.copyfile(wp, dst)
            ctx.working_pdf = dst
        ir.add_decision(stage="rerun", rule="rerun.from_snapshot", outcome=str(chosen.name),
                        reason=f"re-executing stages after '{from_stage}' using cached IR from run {prev_run}"
                        + (" (user-edited IR)" if ir_override else ""))
        return ir, stage

    def _persist(self, run_id: str, outcome, metrics: dict, run_dir: Path) -> None:
        with self.db.session() as s:
            run = s.get(Run, run_id)
            run.status = outcome.status
            run.error = outcome.error
            run.route = outcome.route
            run.metrics = json.loads(json.dumps(metrics, default=str))
            run.run_dir = str(run_dir)
            run.finished = now()
            run.duration_s = outcome.duration_s
            for r in outcome.stages:
                s.add(StageRun(run_id=run_id, idx=r.index, stage=r.stage, adapter=r.adapter,
                               adapter_version=r.adapter_version, status=r.status, duration_s=r.duration_s,
                               summary=(r.summary or "")[:4000], cache_hit=r.cache_hit, error=r.error,
                               fallback_from=r.fallback_from, counts=json.loads(json.dumps(r.counts, default=str)),
                               usage=json.loads(json.dumps(r.usage, default=str))))
            for kind, p in outcome.artifacts.items():
                pp = Path(p)
                if pp.is_file():
                    s.add(Artifact(run_id=run_id, kind=kind, path=str(pp), sha256=sha256_file(pp),
                                   size_bytes=pp.stat().st_size, media_type=MEDIA.get(pp.suffix, "application/octet-stream")))
            s.commit()

    def mark_failed(self, run_id: str, error: str) -> None:
        with self.db.session() as s:
            run = s.get(Run, run_id)
            if run is not None and run.status in ("queued", "running"):
                run.status = "failed"
                run.error = error
                run.finished = now()
                s.commit()

    # ------------------------------------------------------------------ high level
    def process_file(self, path: Path, pipeline: str = "auto", options: Optional[dict] = None,
                     label: Optional[str] = None) -> RunSummary:
        doc = self.ingest(path)
        job = self.create_job("remediate", {"document_id": doc.id, "pipeline": pipeline}, label)
        run = self.create_run(job.id, doc.id, pipeline, options)
        return self.execute_run(run.id)

    def submit(self, kind: str, document_ids: list[str], pipelines: list[str], options: Optional[dict] = None,
               repeats: int = 1, label: Optional[str] = None) -> tuple[Job, list[Run]]:
        job = self.create_job(kind, {"documents": document_ids, "pipelines": pipelines, "repeats": repeats,
                                     "options": {k: v for k, v in (options or {}).items() if k != "ir_override"}}, label)
        runs = []
        for d in document_ids:
            for p in pipelines:
                for r in range(repeats):
                    runs.append(self.create_run(job.id, d, p, options, repeat_index=r))
        return job, runs

    def rerun(self, run_id: str, from_stage: str, pipeline: Optional[str] = None,
              ir_override: Optional[str] = None, options: Optional[dict] = None) -> Run:
        with self.db.session() as s:
            prev = s.get(Run, run_id)
            if prev is None:
                raise KeyError(run_id)
            doc_id, prev_pipeline, prev_opts = prev.document_id, prev.pipeline, dict(prev.options or {})
        if prev_pipeline == "auto" and pipeline is None:
            route = self.get_run(run_id)["route"] or {}
            pipeline = route.get("pipeline", "baseline")
        job = self.create_job("rerun", {"rerun_of": run_id, "from_stage": from_stage, "pipeline": pipeline or prev_pipeline})
        opts = {**prev_opts, **(options or {})}
        if ir_override:
            opts["ir_override"] = str(ir_override)
        return self.create_run(job.id, doc_id, pipeline or prev_pipeline, opts, rerun_of=run_id, from_stage=from_stage)

    # ------------------------------------------------------------------ queries
    def get_run(self, run_id: str) -> dict[str, Any]:
        with self.db.session() as s:
            run = s.get(Run, run_id)
            if run is None:
                raise KeyError(run_id)
            stages = s.scalars(select(StageRun).where(StageRun.run_id == run_id).order_by(StageRun.idx)).all()
            arts = s.scalars(select(Artifact).where(Artifact.run_id == run_id)).all()
            decisions = []
            if run.run_dir and (Path(run.run_dir) / "manifest.json").exists():
                decisions = json.loads((Path(run.run_dir) / "manifest.json").read_text())["decisions"]
            return {"id": run.id, "job_id": run.job_id, "document_id": run.document_id, "pipeline": run.pipeline,
                    "pipeline_hash": run.pipeline_hash, "status": run.status, "error": run.error, "route": run.route,
                    "metrics": run.metrics, "rerun_of": run.rerun_of, "from_stage": run.from_stage,
                    "repeat_index": run.repeat_index, "created": run.created, "started": run.started,
                    "finished": run.finished, "duration_s": run.duration_s,
                    "stages": [{"idx": x.idx, "stage": x.stage, "adapter": x.adapter, "version": x.adapter_version,
                                "status": x.status, "duration_s": x.duration_s, "summary": x.summary,
                                "cache_hit": x.cache_hit, "error": x.error, "fallback_from": x.fallback_from,
                                "usage": x.usage} for x in stages],
                    "artifacts": [{"kind": a.kind, "sha256": a.sha256, "size_bytes": a.size_bytes,
                                   "media_type": a.media_type} for a in arts],
                    "decisions": decisions}

    def artifact_path(self, run_id: str, kind: str) -> Path:
        with self.db.session() as s:
            a = s.scalar(select(Artifact).where(Artifact.run_id == run_id, Artifact.kind == kind))
            if a is None:
                raise KeyError(f"{run_id}/{kind}")
            return Path(a.path)

    def get_job(self, job_id: str) -> dict[str, Any]:
        with self.db.session() as s:
            job = s.get(Job, job_id)
            if job is None:
                raise KeyError(job_id)
            runs = s.scalars(select(Run).where(Run.job_id == job_id).order_by(Run.created)).all()
            statuses = [r.status for r in runs]
            if any(st in ("queued", "running") for st in statuses):
                agg = "running" if any(st == "running" for st in statuses) else "queued"
            elif statuses and all(st == "succeeded" for st in statuses):
                agg = "succeeded"
            elif statuses and all(st == "failed" for st in statuses):
                agg = "failed"
            else:
                agg = "completed_with_issues" if statuses else "empty"
            return {"id": job.id, "kind": job.kind, "label": job.label, "params": job.params, "created": job.created,
                    "status": agg, "runs": [{"id": r.id, "document_id": r.document_id, "pipeline": r.pipeline,
                                             "status": r.status, "repeat_index": r.repeat_index,
                                             "duration_s": r.duration_s, "error": r.error} for r in runs]}

    def list_documents(self) -> list[dict[str, Any]]:
        with self.db.session() as s:
            return [{"id": d.id, "filename": d.filename, "sha256": d.sha256, "pages": d.page_count,
                     "pdf_version": d.pdf_version, "size_bytes": d.size_bytes, "created": d.created}
                    for d in s.scalars(select(Document).order_by(Document.created.desc())).all()]

    def compare_runs(self, run_ids: list[str]) -> list[dict[str, Any]]:
        rows = []
        for rid in run_ids:
            r = self.get_run(rid)
            m = r["metrics"] or {}
            with self.db.session() as s:
                d = s.get(Document, r["document_id"])
                run_row = s.get(Run, rid)
                own = ((run_row.options or {}) if run_row else {}).get("source_filename")  # D70: the submitter's name
                fname = own or (d.filename if d else None)
            rows.append({"run_id": rid, "document_id": r["document_id"], "filename": fname, "pipeline": r["pipeline"],
                         "status": r["status"], "route": (r["route"] or {}).get("pipeline"),
                         "structure_adapter": next((x["adapter"] for x in r["stages"] if x["stage"] == "structure"), None),
                         "enrich_adapters": "+".join(x["adapter"] for x in r["stages"] if x["stage"] == "enrich"),
                         "requirements_pass": m.get("requirements_pass"), "requirements_fail": m.get("requirements_fail"),
                         "verapdf_failed_rules": m.get("verapdf_failed_rules"),
                         "structural_pass_rate": m.get("structural_checks_pass_rate"),
                         "experimental_score": m.get("experimental_wcag3_inspired_score"),
                         "pdfeval_T": (m.get("pdfeval") or {}).get("T"),
                         "pdfeval_status": (m.get("pdfeval") or {}).get("conformance_status")
                         if (m.get("pdfeval") or {}).get("ran") else "not run",
                         "conformance_claimed": m.get("conformance_claimed"),
                         "duration_s": r["duration_s"], "ai_cost_usd": (m.get("ai") or {}).get("estimated_cost_usd")})
        return rows


def _issue_counts(ir) -> dict[str, int]:
    if ir is None:
        return {}
    out: dict[str, int] = {}
    for i in ir.issues:
        out[i.severity.value] = out.get(i.severity.value, 0) + 1
    return out
