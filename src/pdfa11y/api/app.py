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
from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.security import APIKeyHeader
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from pdfa11y import __version__
from pdfa11y.api.auth import KeyStore
from pdfa11y.application.services import InputError, Service
from pdfa11y.infrastructure.db import ApiKey
from pdfa11y.infrastructure.storage import safe_filename

ARTIFACT_KINDS = ["output_pdf", "ir", "evaluation_report", "manifest", "verapdf_report", "write_mapping", "ai_calls",
                  "working_pdf", "pdfeval_report", "pdfeval_report_html"]


class RunOptions(BaseModel):
    validation_profile: Optional[Literal["auto", "ua1", "ua2", "wt1a", "wt1r"]] = None
    no_ocr: bool = False
    no_cache: bool = False
    no_conformance_claim: bool = False
    ground_truth: Optional[dict[str, Any]] = None
    # bring your own key: provider of the key sent in the X-AI-Key header (remediation roles llm and vlm only)
    ai_provider: Optional[Literal["openai", "anthropic", "gemini"]] = None
    ai_model: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9._:/\-]{1,80}$",
                                    description="model of ai_provider (default per provider, see docs/api.md)")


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


def run_summary(r: dict) -> dict:
    """Short status of a run (default of GET /runs/{id}); the full record stays available with ?details=true."""
    rid = r["id"]
    m = r.get("metrics") or {}
    out = {"run_id": rid, "status": r["status"], "pipeline": r["pipeline"],
           "route": (r.get("route") or {}).get("route"), "duration_s": r.get("duration_s"),
           "verapdf_compliant": m.get("verapdf_compliant"), "error": r.get("error")}
    incomplete = [s["adapter"] for s in r.get("stages") or [] if s.get("status") in ("partial", "failed", "unavailable")]
    if incomplete:
        out["incomplete_steps"] = incomplete
    if any(a.get("kind") == "output_pdf" for a in r.get("artifacts") or []):
        out["output_pdf"] = f"/runs/{rid}/artifacts/output_pdf"
    out["details"] = f"/runs/{rid}?details=true"
    return out


def create_app(service: Optional[Service] = None, embedded_worker: Optional[bool] = None,
               auth: Optional[bool] = None) -> FastAPI:
    svc = service or Service()
    auth_on = (svc.settings.api_auth != "off") if auth is None else auth
    keys = KeyStore(svc.db)
    header = APIKeyHeader(name="X-API-Key", auto_error=False, description="API key (pa11y_...)")
    ai_key_header = APIKeyHeader(name="X-AI-Key", auto_error=False, scheme_name="UserAIKey",
                                 description="optional own provider key for options.ai_provider (OpenAI, Anthropic, "
                                             "Gemini); kept in memory for the run only, never stored")

    def current_key(request: Request, x_api_key: Optional[str] = Depends(header)) -> Optional[ApiKey]:
        """None when authentication is off (local use); otherwise the valid, non-throttled key or 401/429."""
        if not auth_on:
            return None
        plain = x_api_key
        if not plain:
            a = request.headers.get("authorization", "")
            plain = a[7:].strip() if a.lower().startswith("bearer ") else None
        k = keys.lookup(plain or "")
        if k is None:
            raise HTTPException(401, "missing or invalid API key (header X-API-Key)", headers={"WWW-Authenticate": "Bearer"})
        if not keys.allow_request(k):
            raise HTTPException(429, f"rate limit: {k.requests_per_minute} requests per minute")
        return k

    def admin_only(key: Optional[ApiKey]) -> None:
        if key is not None and not key.admin:
            raise HTTPException(403, "admin key required")

    def check_doc(key: Optional[ApiKey], doc_id: str) -> None:
        if key is not None and not keys.has(key, "document", doc_id):
            raise HTTPException(404, "document not found")

    def check_job(key: Optional[ApiKey], job_id: str) -> None:
        if key is not None and not keys.has(key, "job", job_id):
            raise HTTPException(404, "job not found")

    def check_run(key: Optional[ApiKey], run_id: str) -> None:
        if key is not None and not keys.owns_run(key, run_id):
            raise HTTPException(404, "run not found")

    def check_submit(key: Optional[ApiKey], pipelines: list[str], opts: dict, n_runs: int) -> dict:
        """Pipelines allowed for the key, GenAI only with permission, daily quota; returns the run options."""
        if key is None or key.admin:
            return opts
        allowed = keys.allowed_pipelines(key)
        bad = [p for p in pipelines if allowed is not None and p not in allowed]
        if bad:
            raise HTTPException(403, f"pipeline(s) {bad} not allowed for this key; allowed: {sorted(allowed or [])}")
        if not key.allow_ai:
            from pdfa11y.pipeline.config import load_pipeline
            from pdfa11y.pipeline.registry import get_adapter
            for p in pipelines:
                cfg = load_pipeline(p)
                if any(getattr(get_adapter(st.adapter), "uses_genai", False) for st in cfg.steps if not st.optional):
                    raise HTTPException(403, f"pipeline {p!r} needs GenAI, which this key may not use")
            opts = {**opts, "deny_external_ai": True}
        used = keys.runs_last_24h(key)
        if used + n_runs > key.runs_per_day:
            raise HTTPException(429, f"quota: {key.runs_per_day} runs per 24 h ({used} used)")
        return opts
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

    async def _ingest(upload: UploadFile, key: Optional[ApiKey] = None):
        tmp = await _save_upload(upload)
        try:
            doc = svc.ingest(tmp, upload.filename)
        except InputError as exc:
            raise HTTPException(422, str(exc))
        finally:
            shutil.rmtree(tmp.parent, ignore_errors=True)
        if key is not None:
            if not key.admin and doc.page_count > key.max_pages:
                raise HTTPException(413, f"document has {doc.page_count} pages; this key allows {key.max_pages}")
            keys.grant(key, "document", doc.id, label=safe_filename(upload.filename or "upload.pdf"))
        return doc

    def _own_name(key: Optional[ApiKey], doc) -> str:
        """D70: the file name this key uploaded the document under (documents are shared by content; the stored name
        belongs to the first uploader). Without authentication (local use) the stored name."""
        if key is None:
            return doc.filename
        label = keys.grants(key, "document").get(doc.id, (None, None))[0]
        return label or ("document.pdf" if not key.admin else doc.filename)

    def _accepted(job, runs) -> JobAccepted:
        return JobAccepted(job_id=job.id, run_ids=[r.id for r in runs],
                           links={"job": f"/jobs/{job.id}", **{r.id: f"/runs/{r.id}" for r in runs}})

    def _byok(key: Optional[ApiKey], options: dict, ai_key: Optional[str], n_runs: int) -> tuple[dict, Optional[str]]:
        """Validate a user-supplied AI key; put it into the in-memory vault and keep only a reference in the options."""
        provider, model = options.pop("ai_provider", None), options.pop("ai_model", None)
        if not ai_key and not provider:
            return options, None
        if not ai_key or not provider:
            raise HTTPException(422, "an own AI key needs both the X-AI-Key header and options.ai_provider")
        if key is not None and not key.admin and not key.allow_ai:
            raise HTTPException(403, "this key may not use GenAI, also not with an own AI key")
        if not use_worker:
            raise HTTPException(503, "own AI keys need the API's embedded worker (PDFA11Y_EMBEDDED_WORKER=true)")
        from pdfa11y.adapters.ai.gateway import BYOK_PROVIDERS, byok_env
        from pdfa11y.infrastructure.secrets import VAULT
        model = model or BYOK_PROVIDERS[provider][1]
        ref = VAULT.put(byok_env(provider, model, ai_key.strip()), uses=n_runs)
        return {**options, "byok": {"ref": ref, "provider": provider, "model": model}}, ref

    def _submit(kind, doc_ids, pipelines, options, repeats=1, key: Optional[ApiKey] = None,
                ai_key: Optional[str] = None):
        for d in doc_ids:
            check_doc(key, d)
        n_runs = len(doc_ids) * len(pipelines) * max(1, repeats)
        options, ref = _byok(key, dict(options or {}), ai_key, n_runs)
        try:
            options = check_submit(key, pipelines, options, n_runs)
            job, runs = svc.submit(kind, doc_ids, pipelines, options, repeats)
        except (InputError, KeyError) as exc:
            if ref:
                from pdfa11y.infrastructure.secrets import VAULT
                VAULT.discard(ref)
            raise HTTPException(422, str(exc))
        except HTTPException:
            if ref:
                from pdfa11y.infrastructure.secrets import VAULT
                VAULT.discard(ref)
            raise
        if key is not None:
            keys.grant(key, "job", job.id)
            # D70: each run uses the file name of this key's upload (title fallback, report), not the first uploader's
            names = {d: lab for d, (lab, _) in keys.grants(key, "document").items() if lab}
            for r in runs:
                if r.document_id in names:
                    svc.set_run_option(r.id, "source_filename", names[r.document_id])
        return job, runs

    @app.get("/health", tags=["system"])
    def health():
        return {"status": "ok", "version": __version__, "embedded_worker": use_worker}

    @app.get("/capabilities", tags=["system"])
    def capabilities(key: Optional[ApiKey] = Depends(current_key)):
        from pdfa11y.infrastructure.capabilities import capabilities_report
        from pdfa11y.pipeline.registry import adapter_catalogue
        from pdfa11y.adapters.ai.gateway import BYOK_PROVIDERS
        return {"capabilities": capabilities_report(), "adapters": adapter_catalogue(),
                "own_ai_keys": {"available": use_worker, "header": "X-AI-Key", "roles": ["llm", "vlm"],
                                "providers": {p: {"default_model": m} for p, (_, m) in BYOK_PROVIDERS.items()}}}

    @app.get("/pipelines", tags=["pipelines"])
    def pipelines(key: Optional[ApiKey] = Depends(current_key)):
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
    def pipeline(name: str, key: Optional[ApiKey] = Depends(current_key)):
        from pdfa11y.pipeline.config import load_pipeline
        try:
            return load_pipeline(name).model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(404, str(exc))

    @app.post("/pipelines/validate", tags=["pipelines"])
    def validate(config: str = Body(..., media_type="text/plain", description="pipeline YAML"), key: Optional[ApiKey] = Depends(current_key)):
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
    async def upload_document(file: UploadFile = File(...), key: Optional[ApiKey] = Depends(current_key)):
        doc = await _ingest(file, key)
        return {"id": doc.id, "sha256": doc.sha256, "filename": _own_name(key, doc), "pages": doc.page_count,
                "pdf_version": doc.pdf_version}

    @app.get("/documents", tags=["documents"])
    def documents(key: Optional[ApiKey] = Depends(current_key)):
        docs = svc.list_documents()
        if key is not None and not key.admin:
            mine = keys.grants(key, "document")
            # D70: name and time of this key's own upload, not those of whoever uploaded the same content first
            docs = [{**d, "filename": mine[d["id"]][0] or "document.pdf", "created": mine[d["id"]][1]}
                    for d in docs if d["id"] in mine]
        return docs

    @app.post("/jobs/remediate", tags=["jobs"], status_code=202, response_model=JobAccepted)
    async def remediate(file: Optional[UploadFile] = File(None), document_id: Optional[str] = Form(None),
                        pipeline: str = Form("auto"), options: str = Form("{}", description="RunOptions as JSON"),
                        key: Optional[ApiKey] = Depends(current_key), ai_key: Optional[str] = Depends(ai_key_header)):
        if file is None and document_id is None:
            raise HTTPException(422, "provide file or document_id")
        doc_id = (await _ingest(file, key)).id if file is not None else document_id
        opts = _opts(RunOptions.model_validate(json.loads(options or "{}")))
        job, runs = _submit("remediate", [doc_id], [pipeline], opts, key=key, ai_key=ai_key)
        return _accepted(job, runs)

    @app.post("/jobs/evaluate", tags=["jobs"], status_code=202, response_model=JobAccepted)
    async def evaluate(file: Optional[UploadFile] = File(None), document_id: Optional[str] = Form(None),
                       options: str = Form("{}"), key: Optional[ApiKey] = Depends(current_key)):
        if file is None and document_id is None:
            raise HTTPException(422, "provide file or document_id")
        doc_id = (await _ingest(file, key)).id if file is not None else document_id
        opts = _opts(RunOptions.model_validate(json.loads(options or "{}")))
        job, runs = _submit("evaluate", [doc_id], ["evaluate"], opts, key=key)
        return _accepted(job, runs)

    @app.post("/jobs/fix", tags=["jobs"], status_code=202, response_model=JobAccepted)
    async def fix(file: Optional[UploadFile] = File(None), document_id: Optional[str] = Form(None), key: Optional[ApiKey] = Depends(current_key)):
        if file is None and document_id is None:
            raise HTTPException(422, "provide file or document_id")
        doc_id = (await _ingest(file, key)).id if file is not None else document_id
        job, runs = _submit("fix", [doc_id], ["fix_metadata"], {}, key=key)
        return _accepted(job, runs)

    @app.post("/jobs/batch", tags=["jobs"], status_code=202, response_model=JobAccepted)
    async def batch_upload(files: list[UploadFile] = File(...), pipeline: str = Form("auto"), options: str = Form("{}"),
                           key: Optional[ApiKey] = Depends(current_key), ai_key: Optional[str] = Depends(ai_key_header)):
        ids = [(await _ingest(f, key)).id for f in files]
        job, runs = _submit("batch", ids, [pipeline], _opts(RunOptions.model_validate(json.loads(options or "{}"))),
                            key=key, ai_key=ai_key)
        return _accepted(job, runs)

    @app.post("/jobs/batch-documents", tags=["jobs"], status_code=202, response_model=JobAccepted)
    def batch_docs(req: BatchRequest, key: Optional[ApiKey] = Depends(current_key),
                   ai_key: Optional[str] = Depends(ai_key_header)):
        job, runs = _submit("batch", req.document_ids, [req.pipeline], _opts(req.options), key=key, ai_key=ai_key)
        return _accepted(job, runs)

    @app.post("/jobs/compare", tags=["jobs"], status_code=202, response_model=JobAccepted)
    def compare(req: CompareRequest, key: Optional[ApiKey] = Depends(current_key),
                ai_key: Optional[str] = Depends(ai_key_header)):
        job, runs = _submit("compare", [req.document_id], req.pipelines, _opts(req.options), req.repeats, key=key,
                            ai_key=ai_key)
        return _accepted(job, runs)

    @app.get("/jobs/{job_id}", tags=["jobs"])
    def job(job_id: str, key: Optional[ApiKey] = Depends(current_key)):
        check_job(key, job_id)
        try:
            return svc.get_job(job_id)
        except KeyError:
            raise HTTPException(404, "job not found")

    @app.get("/jobs/{job_id}/comparison", tags=["jobs"])
    def job_comparison(job_id: str, key: Optional[ApiKey] = Depends(current_key)):
        check_job(key, job_id)
        try:
            j = svc.get_job(job_id)
        except KeyError:
            raise HTTPException(404, "job not found")
        return {"job_id": job_id, "status": j["status"], "rows": svc.compare_runs([r["id"] for r in j["runs"]])}

    @app.get("/runs/{run_id}", tags=["runs"])
    def run(run_id: str, details: bool = Query(False, description="full record: stages, decisions, metrics, artifacts"),
            key: Optional[ApiKey] = Depends(current_key)):
        """Status of a run: a short summary by default, the full record with `?details=true`."""
        check_run(key, run_id)
        try:
            r = svc.get_run(run_id)
        except KeyError:
            raise HTTPException(404, "run not found")
        return r if details else run_summary(r)

    @app.get("/runs/{run_id}/report", tags=["runs"])
    def run_report(run_id: str, key: Optional[ApiKey] = Depends(current_key)):
        check_run(key, run_id)
        try:
            return json.loads(svc.artifact_path(run_id, "evaluation_report").read_text())
        except KeyError:
            raise HTTPException(404, "no evaluation report (run not finished or failed)")

    @app.get("/runs/{run_id}/artifacts/{kind}", tags=["runs"])
    def artifact(run_id: str, kind: str, key: Optional[ApiKey] = Depends(current_key)):
        check_run(key, run_id)
        if kind not in ARTIFACT_KINDS:
            raise HTTPException(400, f"unknown artifact kind; one of {ARTIFACT_KINDS}")
        try:
            p = svc.artifact_path(run_id, kind)
        except KeyError:
            raise HTTPException(404, "artifact not available")
        media = {".pdf": "application/pdf", ".html": "text/html"}.get(p.suffix, "application/json")
        return FileResponse(p, media_type=media, filename=f"{run_id}-{p.name}")

    @app.post("/runs/{run_id}/rerun", tags=["runs"], status_code=202, response_model=JobAccepted)
    def rerun(run_id: str, req: RerunRequest, key: Optional[ApiKey] = Depends(current_key)):
        """Re-execute the stages after `from_stage` from the cached IR, optionally with reviewed IR edits."""
        check_run(key, run_id)
        rerun_opts = _opts(req.options)
        if rerun_opts.get("ai_provider") or rerun_opts.get("ai_model"):
            raise HTTPException(422, "own AI keys are not supported for reruns; submit a new job")
        if key is not None:
            rerun_opts = check_submit(key, [req.pipeline or svc.get_run(run_id)["pipeline"]], rerun_opts, 1)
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
            new = svc.rerun(run_id, req.from_stage, req.pipeline, str(ir_path) if ir_path else None, rerun_opts)
        except KeyError:
            raise HTTPException(404, "run not found")
        except InputError as exc:
            raise HTTPException(422, str(exc))
        if key is not None:
            keys.grant(key, "job", new.job_id)
        return JobAccepted(job_id=new.job_id, run_ids=[new.id], links={new.id: f"/runs/{new.id}"})

    @app.post("/experiments", tags=["experiments"], status_code=202)
    def experiment(spec: dict[str, Any] = Body(..., description="experiment spec (see docs/experiments.md)"), key: Optional[ApiKey] = Depends(current_key)):
        admin_only(key)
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
    def experiment_status(name: str, key: Optional[ApiKey] = Depends(current_key)):
        admin_only(key)
        r = state.get("experiments", {}).get(name)
        if r is None:
            raise HTTPException(404, "unknown experiment (only experiments started by this API process)")
        return {k: v for k, v in r.items() if k != "summary"} | ({"summary": r["summary"]} if "summary" in r else {})

    _ = Query
    return app
