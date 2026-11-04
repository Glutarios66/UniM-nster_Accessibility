"""REST API (FastAPI).  Uses the same application service as the CLI.

Long-running work never runs in request handlers: endpoints create queued runs
that are executed by the embedded worker pool (process-isolated) or by separate
``pdfa11y worker`` processes sharing the database.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from fastapi import Body, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from pdfa11y import __version__
from pdfa11y.application.services import InputError, Service
from pdfa11y.infrastructure.storage import safe_filename

ARTIFACT_KINDS = ["output_pdf", "ir", "evaluation_report", "manifest", "verapdf_report", "write_mapping", "ai_calls",
                  "working_pdf"]


class RunOptions(BaseModel):
    semantic_eval: bool = False
    semantic_repeats: int = 1
    validation_profile: Optional[Literal["auto", "ua1", "ua2", "wt1a", "wt1r"]] = None
    no_ocr: bool = False
    no_cache: bool = False
    no_conformance_claim: bool = False
    ground_truth: Optional[dict[str, Any]] = None


class JobAccepted(BaseModel):
    job_id: str
    run_ids: list[str]
    status: str = "queued"
    links: dict[str, str] = Field(default_factory=dict)


class IREdit(BaseModel):
    element_id: str
    role: Optional[str] = None
    alt: Optional[str] = None
    lang: Optional[str] = None


class RerunRequest(BaseModel):
    from_stage: Literal["parse", "text_recovery", "layout", "structure", "enrich", "write"]
    pipeline: Optional[str] = None
    edits: list[IREdit] = Field(default_factory=list)
    options: Optional[RunOptions] = None


class CompareRequest(BaseModel):
    document_id: str
    pipelines: list[str]
    repeats: int = 1
    options: Optional[RunOptions] = None


class BatchRequest(BaseModel):
    document_ids: list[str]
    pipeline: str = "auto"
    options: Optional[RunOptions] = None


def _opts(o: Optional[RunOptions]) -> dict[str, Any]:
    return {k: v for k, v in (o.model_dump() if o else {}).items() if v not in (None, False)}


def create_app(service: Optional[Service] = None, embedded_worker: Optional[bool] = None) -> FastAPI:
    svc = service or Service()
    use_worker = svc.settings.embedded_worker if embedded_worker is None else embedded_worker
    state: dict[str, Any] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if use_worker:
            from pdfa11y.workers.worker import WorkerPool, recover_stale
            recover_stale(svc.db, svc.settings.run_timeout_s + 120)
            pool = WorkerPool(svc.db, svc.settings.worker_concurrency, svc.settings.run_timeout_s, svc.mark_failed)
            pool.start()
            state["pool"] = pool
        yield
        if "pool" in state:
            state["pool"].stop()

    app = FastAPI(title="pdfa11y API", version=__version__, lifespan=lifespan,
                  description="Open-source PDF accessibility remediation framework: remediation, deterministic fixing "
                              "and evaluation of existing PDFs. Long-running operations are asynchronous jobs.")

    async def _save_upload(upload: UploadFile) -> Path:
        limit = svc.settings.max_upload_mb * 1024 * 1024
        tmpdir = Path(tempfile.mkdtemp(prefix="pdfa11y-up-"))
        dst = tmpdir / safe_filename(upload.filename or "upload.pdf")
        size = 0
        with open(dst, "wb") as fh:
            while chunk := await upload.read(1 << 20):
                size += len(chunk)
                if size > limit:
                    fh.close()
                    shutil.rmtree(tmpdir, ignore_errors=True)
                    raise HTTPException(413, f"upload exceeds {svc.settings.max_upload_mb} MB")
                fh.write(chunk)
        return dst

    async def _ingest(upload: UploadFile):
        tmp = await _save_upload(upload)
        try:
            return svc.ingest(tmp, upload.filename)
        except InputError as exc:
            raise HTTPException(422, str(exc))
        finally:
            shutil.rmtree(tmp.parent, ignore_errors=True)

    def _accepted(job, runs) -> JobAccepted:
        return JobAccepted(job_id=job.id, run_ids=[r.id for r in runs],
                           links={"job": f"/jobs/{job.id}", **{r.id: f"/runs/{r.id}" for r in runs}})

    def _submit(kind, doc_ids, pipelines, options, repeats=1):
        try:
            return svc.submit(kind, doc_ids, pipelines, options, repeats)
        except (InputError, KeyError) as exc:
            raise HTTPException(422, str(exc))

    @app.get("/health", tags=["system"])
    def health():
        return {"status": "ok", "version": __version__, "embedded_worker": use_worker}

    @app.get("/capabilities", tags=["system"])
    def capabilities():
        from pdfa11y.infrastructure.capabilities import capabilities_report
        from pdfa11y.pipeline.registry import adapter_catalogue
        return {"capabilities": capabilities_report(), "adapters": adapter_catalogue()}

    @app.get("/pipelines", tags=["pipelines"])
    def pipelines():
        from pdfa11y.pipeline.config import list_pipeline_files, load_pipeline
        from pdfa11y.pipeline.registry import validate_pipeline
        out = []
        for name in list_pipeline_files():
            cfg = load_pipeline(name)
            issues = validate_pipeline(cfg)
            out.append({"name": name, "strategy": cfg.strategy, "kind": cfg.kind, "description": cfg.description.strip(),
                        "hash": cfg.config_hash(), "issues": [i.__dict__ for i in issues]})
        return out

    @app.get("/pipelines/{name}", tags=["pipelines"])
    def pipeline(name: str):
        from pdfa11y.pipeline.config import load_pipeline
        try:
            return load_pipeline(name).model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(404, str(exc))

    @app.post("/pipelines/validate", tags=["pipelines"])
    def validate(config: str = Body(..., media_type="text/plain", description="pipeline YAML")):
        from pdfa11y.pipeline.config import PipelineConfig
        from pdfa11y.pipeline.registry import validate_pipeline
        try:
            cfg = PipelineConfig.model_validate(yaml.safe_load(config))
        except Exception as exc:
            return {"valid": False, "errors": [str(exc)]}
        issues = validate_pipeline(cfg)
        return {"valid": not any(i.level == "error" for i in issues), "issues": [i.__dict__ for i in issues],
                "hash": cfg.config_hash()}

    @app.post("/documents", tags=["documents"], status_code=201)
    async def upload_document(file: UploadFile = File(...)):
        doc = await _ingest(file)
        return {"id": doc.id, "sha256": doc.sha256, "filename": doc.filename, "pages": doc.page_count,
                "pdf_version": doc.pdf_version}

    @app.get("/documents", tags=["documents"])
    def documents():
        return svc.list_documents()

    @app.post("/jobs/remediate", tags=["jobs"], status_code=202, response_model=JobAccepted)
    async def remediate(file: Optional[UploadFile] = File(None), document_id: Optional[str] = Form(None),
                        pipeline: str = Form("auto"), options: str = Form("{}", description="RunOptions as JSON")):
        if file is None and document_id is None:
            raise HTTPException(422, "provide file or document_id")
        doc_id = (await _ingest(file)).id if file is not None else document_id
        opts = _opts(RunOptions.model_validate(json.loads(options or "{}")))
        job, runs = _submit("remediate", [doc_id], [pipeline], opts)
        return _accepted(job, runs)

    @app.post("/jobs/evaluate", tags=["jobs"], status_code=202, response_model=JobAccepted)
    async def evaluate(file: Optional[UploadFile] = File(None), document_id: Optional[str] = Form(None),
                       options: str = Form("{}")):
        if file is None and document_id is None:
            raise HTTPException(422, "provide file or document_id")
        doc_id = (await _ingest(file)).id if file is not None else document_id
        opts = _opts(RunOptions.model_validate(json.loads(options or "{}")))
        job, runs = _submit("evaluate", [doc_id], ["evaluate"], opts)
        return _accepted(job, runs)

    @app.post("/jobs/fix", tags=["jobs"], status_code=202, response_model=JobAccepted)
    async def fix(file: Optional[UploadFile] = File(None), document_id: Optional[str] = Form(None)):
        if file is None and document_id is None:
            raise HTTPException(422, "provide file or document_id")
        doc_id = (await _ingest(file)).id if file is not None else document_id
        job, runs = _submit("fix", [doc_id], ["fix_metadata"], {})
        return _accepted(job, runs)

    @app.post("/jobs/batch", tags=["jobs"], status_code=202, response_model=JobAccepted)
    async def batch_upload(files: list[UploadFile] = File(...), pipeline: str = Form("auto"), options: str = Form("{}")):
        ids = [(await _ingest(f)).id for f in files]
        job, runs = _submit("batch", ids, [pipeline], _opts(RunOptions.model_validate(json.loads(options or "{}"))))
        return _accepted(job, runs)

    @app.post("/jobs/batch-documents", tags=["jobs"], status_code=202, response_model=JobAccepted)
    def batch_docs(req: BatchRequest):
        job, runs = _submit("batch", req.document_ids, [req.pipeline], _opts(req.options))
        return _accepted(job, runs)

    @app.post("/jobs/compare", tags=["jobs"], status_code=202, response_model=JobAccepted)
    def compare(req: CompareRequest):
        job, runs = _submit("compare", [req.document_id], req.pipelines, _opts(req.options), req.repeats)
        return _accepted(job, runs)

    @app.get("/jobs/{job_id}", tags=["jobs"])
    def job(job_id: str):
        try:
            return svc.get_job(job_id)
        except KeyError:
            raise HTTPException(404, "job not found")

    @app.get("/jobs/{job_id}/comparison", tags=["jobs"])
    def job_comparison(job_id: str):
        try:
            j = svc.get_job(job_id)
        except KeyError:
            raise HTTPException(404, "job not found")
        return {"job_id": job_id, "status": j["status"], "rows": svc.compare_runs([r["id"] for r in j["runs"]])}

    @app.get("/runs/{run_id}", tags=["runs"])
    def run(run_id: str):
        try:
            return svc.get_run(run_id)
        except KeyError:
            raise HTTPException(404, "run not found")

    @app.get("/runs/{run_id}/report", tags=["runs"])
    def run_report(run_id: str):
        try:
            return json.loads(svc.artifact_path(run_id, "evaluation_report").read_text())
        except KeyError:
            raise HTTPException(404, "no evaluation report (run not finished or failed)")

    @app.get("/runs/{run_id}/artifacts/{kind}", tags=["runs"])
    def artifact(run_id: str, kind: str):
        if kind not in ARTIFACT_KINDS:
            raise HTTPException(400, f"unknown artifact kind; one of {ARTIFACT_KINDS}")
        try:
            p = svc.artifact_path(run_id, kind)
        except KeyError:
            raise HTTPException(404, "artifact not available")
        media = "application/pdf" if p.suffix == ".pdf" else "application/json"
        return FileResponse(p, media_type=media, filename=f"{run_id}-{p.name}")

    @app.post("/runs/{run_id}/rerun", tags=["runs"], status_code=202, response_model=JobAccepted)
    def rerun(run_id: str, req: RerunRequest):
        """Re-execute the stages after `from_stage` from the cached IR, optionally with reviewed IR edits."""
        from pdfa11y.ir.io import load_ir, save_ir
        from pdfa11y.ir.models import Provenance, Role
        from pdfa11y.ir.validation import validate_ir
        ir_path = None
        try:
            if req.edits:
                src = svc.artifact_path(run_id, "ir")
                ir = load_ir(src)
                for e in req.edits:
                    el = ir.elements.get(e.element_id)
                    if el is None:
                        raise HTTPException(422, f"unknown element {e.element_id}")
                    if e.role:
                        el.role = Role(e.role)
                        el.heading_level = el.role.heading_level
                    if e.alt is not None:
                        el.alt = e.alt
                        el.attributes["alt_source"] = "manual"
                    if e.lang:
                        el.lang = e.lang
                    el.provenance.append(Provenance(stage="review", adapter="api:rerun-edit", method="manual-edit"))
                v = validate_ir(ir)
                if not v.ok:
                    raise HTTPException(422, "edits produce invalid IR: " + "; ".join(v.errors[:5]))
                ir_path = svc.storage.run_dir(run_id) / f"ir_edited_{len(list(svc.storage.run_dir(run_id).glob('ir_edited_*')))}.json"
                save_ir(ir, ir_path)
            new = svc.rerun(run_id, req.from_stage, req.pipeline, str(ir_path) if ir_path else None, _opts(req.options))
        except KeyError:
            raise HTTPException(404, "run not found")
        except InputError as exc:
            raise HTTPException(422, str(exc))
        return JobAccepted(job_id=new.job_id, run_ids=[new.id], links={new.id: f"/runs/{new.id}"})

    @app.post("/experiments", tags=["experiments"], status_code=202)
    def experiment(spec: dict[str, Any] = Body(..., description="experiment spec (see docs/experiments.md)")):
        from pdfa11y.application.experiments import ExperimentSpec, run_experiment
        try:
            ExperimentSpec.model_validate(spec)
        except Exception as exc:
            raise HTTPException(422, str(exc))
        spec_dir = svc.settings.home / "experiments" / "specs"
        spec_dir.mkdir(parents=True, exist_ok=True)
        path = spec_dir / f"{spec['name']}-{threading.get_ident()}.yaml"
        path.write_text(yaml.safe_dump(spec), encoding="utf-8")
        result: dict[str, Any] = {"status": "running", "spec": str(path)}

        def bg():
            try:
                result.update(run_experiment(svc, path), status="finished")
            except Exception as exc:
                result.update(status="failed", error=str(exc))
        threading.Thread(target=bg, daemon=True).start()
        state.setdefault("experiments", {})[spec["name"]] = result
        return {"name": spec["name"], "status": "accepted", "poll": f"/experiments/{spec['name']}"}

    @app.get("/experiments/{name}", tags=["experiments"])
    def experiment_status(name: str):
        r = state.get("experiments", {}).get(name)
        if r is None:
            raise HTTPException(404, "unknown experiment (only experiments started by this API process)")
        return {k: v for k, v in r.items() if k != "summary"} | ({"summary": r["summary"]} if "summary" in r else {})

    _ = Query
    return app
