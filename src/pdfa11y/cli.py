from __future__ import annotations

import json
from datetime import datetime
import logging
import shutil
import sys
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="pdfa11y - remediate existing PDFs into tagged, accessible PDFs and evaluate them.")
pipelines_app = typer.Typer(help="List and validate pipeline configurations.")
ir_app = typer.Typer(help="Inspect and edit IR JSON files (review/edit without blocking automation).")
exp_app = typer.Typer(help="Controlled experiments (documents x pipelines x repeats).")
app.add_typer(pipelines_app, name="pipelines")
app.add_typer(ir_app, name="ir")
app.add_typer(exp_app, name="experiment")
keys_app = typer.Typer(help="API keys for the REST API (pdfa11y serve): create, list, revoke.")
app.add_typer(keys_app, name="keys")


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(level=logging.DEBUG if verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("pdfminer").setLevel(logging.ERROR)


def _svc():
    from pdfa11y.application.services import Service
    return Service()


def _gt_for(path: Path, gt_manifest: Optional[Path]) -> Optional[dict]:
    if gt_manifest is None:
        return None
    man = json.loads(gt_manifest.read_text(encoding="utf-8"))
    base = gt_manifest.parent.resolve()
    rel = path.resolve()
    for key, meta in man.items():
        if (base / key).resolve() == rel:
            return {k: meta[k] for k in ("headings", "lang", "lists", "tables", "figures") if k in meta} or None
    return None


def _auto_out_dir() -> Optional[Path]:
    """Default folder for the remediated PDFs (PDFA11Y_AUTO_OUT, default "out"; "false"/"off"/"" disables)."""
    import os
    v = os.environ.get("PDFA11Y_AUTO_OUT", "out").strip()
    return None if v.lower() in ("", "false", "off", "0", "no") else Path(v)


def _publish_pdf(svc, run_id: str, source: Path, dest_dir: Path) -> Optional[Path]:
    """Copy only the remediated PDF of a run to dest_dir under the source's file name (the run itself stays in var/)."""
    try:
        pdf = svc.artifact_path(run_id, "output_pdf")
    except KeyError:
        return None
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / source.name
    shutil.copyfile(pdf, target)
    return target


def _read_artifact(svc, run_id: str, kind: str) -> Optional[dict]:
    try:
        return json.loads(svc.artifact_path(run_id, kind).read_text(encoding="utf-8"))
    except (KeyError, OSError, ValueError):
        return None


def _print_summary(svc, rs, out: Optional[Path], as_json: bool, details: bool = False, source: Optional[Path] = None,
                   published: Optional[Path] = None) -> None:
    run = svc.get_run(rs.run_id)
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        for kind, name in (("output_pdf", "remediated.pdf"), ("ir", "ir.json"), ("evaluation_report", "evaluation_report.json"),
                           ("manifest", "manifest.json"), ("execution_report", "execution_report.json"), ("verapdf_report", "verapdf_report.json"),
                           ("write_mapping", "write_mapping.json"), ("pdfeval_report", "pdfeval_report.json"),
                           ("pdfeval_report_html", "pdfeval_report.html")):
            try:
                shutil.copyfile(svc.artifact_path(rs.run_id, kind), out / name)
            except KeyError:
                pass
    if as_json:
        typer.echo(json.dumps(run, indent=1, default=str))
        return
    if not details:
        from pdfa11y.cli_text import run_summary_lines
        target = published or (out / "remediated.pdf" if out is not None and (out / "remediated.pdf").exists() else None)
        for line in run_summary_lines(run, _read_artifact(svc, rs.run_id, "execution_report"),
                                      _read_artifact(svc, rs.run_id, "evaluation_report"),
                                      _read_artifact(svc, rs.run_id, "pdfeval_report"),
                                      str(target) if target else None, source.name if source else rs.run_id,
                                      _read_artifact(svc, rs.run_id, "write_mapping")):
            typer.echo(line)
        return
    m = run["metrics"] or {}
    typer.echo(f"run {rs.run_id}  status={run['status']}  pipeline={run['pipeline']}  ({run['duration_s']}s)")
    try:
        from pdfa11y.pipeline.execution_report import render_text
        report = json.loads(svc.artifact_path(rs.run_id, "execution_report").read_text(encoding="utf-8"))
        for line in render_text(report):
            typer.echo(line)
    except KeyError:
        pass
    for st in run["stages"]:
        flag = " (cache)" if st["cache_hit"] else ""
        typer.echo(f"  [{st['status']:>11}] {st['stage']:<13} {st['adapter']:<22} {st['duration_s']:>7.2f}s{flag}  "
                   f"{(st['error'] or st['summary'] or '')[:110]}")
    if m:
        typer.echo(f"  requirements: pass={m.get('requirements_pass')} fail={m.get('requirements_fail')} "
                   f"warning={m.get('requirements_warning')} not_tested={m.get('requirements_not_tested')} "
                   f"unsupported={m.get('requirements_unsupported')} n/a={m.get('requirements_not_applicable')}")
        typer.echo(f"  veraPDF: ran={m.get('verapdf_ran')} profile={m.get('verapdf_profile')} "
                   f"compliant={m.get('verapdf_compliant')} failed_rules={m.get('verapdf_failed_rules')}   "
                   f"PDF/UA identification added: {m.get('conformance_claimed')}")
        typer.echo(f"  experimental WCAG3-inspired score (research metric, not a conformance level): "
                   f"{m.get('experimental_wcag3_inspired_score')}")
        pe = m.get("pdfeval") or {}
        if pe.get("ran"):
            typer.echo(f"  pdfeval (independent, deterministic part only): T={pe.get('T')} "
                       f"status={pe.get('conformance_status')} integrity={pe.get('integrity')} "
                       f"failing={','.join(pe.get('failing') or []) or '-'} ({pe.get('duration_s')}s)")
        else:
            typer.echo(f"  pdfeval: not run ({pe.get('reason', 'unknown')})")
    if run["error"]:
        typer.echo(f"  error: {run['error']}")
    if out is not None:
        typer.echo(f"  outputs copied to {out}")


@app.command()
def process(file: Path = typer.Argument(..., exists=True, dir_okay=False),
            pipeline: str = typer.Option("auto", "--pipeline", "-p", help="auto|baseline|hybrid|image_first|preserve|<yaml>"),
            out: Optional[Path] = typer.Option(None, "--out", "-o", help="copy outputs to this directory"),
            profile: Optional[str] = typer.Option(None, help="veraPDF profile: auto|ua1|ua2|wt1a"),
            no_ocr: bool = typer.Option(False, help="disable OCR text recovery"),
            no_cache: bool = typer.Option(False, help="do not reuse cached stage outputs"),
            gt_manifest: Optional[Path] = typer.Option(None, help="fixture manifest with ground truth"),
            as_json: bool = typer.Option(False, "--json"), verbose: bool = typer.Option(False, "-v"),
            details: bool = typer.Option(False, "--details", help="technical output: stages, internal checks, metrics")):
    """Remediate one PDF (synchronously, recorded in the run database)."""
    _setup_logging(verbose)
    svc = _svc()
    opts = {"no_ocr": no_ocr, "no_cache": no_cache}
    if profile:
        opts["validation_profile"] = profile
    gt = _gt_for(file, gt_manifest)
    if gt:
        opts["ground_truth"] = gt
    if as_json:
        rs = svc.process_file(file, pipeline, opts)
    else:
        # same steps as Service.process_file, with the progress lines of `batch` on stderr
        doc = svc.ingest(file)
        job = svc.create_job("remediate", {"document_id": doc.id, "pipeline": pipeline})
        run = svc.create_run(job.id, doc.id, pipeline, opts)
        rs = _execute_with_progress(svc, run.id, file.name)
    auto = _auto_out_dir()
    target = None
    if out is None and auto is not None and not as_json:
        target = _publish_pdf(svc, rs.run_id, file, auto / file.stem)
    _print_summary(svc, rs, out, as_json, details, file, target)
    if details and target is not None:
        typer.echo(f"  remediated PDF: {target}")
    raise typer.Exit(0 if rs.status in ("succeeded", "partial") else 2)


@app.command()
def fix(file: Path = typer.Argument(..., exists=True, dir_okay=False), out: Optional[Path] = typer.Option(None, "--out", "-o"),
        as_json: bool = typer.Option(False, "--json"),
        details: bool = typer.Option(False, "--details", help="technical output: stages, internal checks, metrics")):
    """Deterministic fixing only (language, title, MarkInfo, DisplayDocTitle, Tabs, bookmarks)."""
    _setup_logging(False)
    svc = _svc()
    rs = svc.process_file(file, "fix_metadata", {"no_cache": False})
    _print_summary(svc, rs, out, as_json, details, file)


@app.command()
def evaluate(file: Path = typer.Argument(..., exists=True, dir_okay=False),
             profile: Optional[str] = typer.Option(None),
             gt_manifest: Optional[Path] = typer.Option(None), out: Optional[Path] = typer.Option(None, "--out", "-o"),
             as_json: bool = typer.Option(False, "--json"),
             details: bool = typer.Option(False, "--details", help="technical output incl. internal requirement results")):
    """Evaluate an existing PDF without modifying it."""
    _setup_logging(False)
    svc = _svc()
    opts: dict = {}
    if profile:
        opts["validation_profile"] = profile
    gt = _gt_for(file, gt_manifest)
    if gt:
        opts["ground_truth"] = gt
    rs = svc.process_file(file, "evaluate", opts)
    _print_summary(svc, rs, out, as_json, details, file)
    rep = json.loads(svc.artifact_path(rs.run_id, "evaluation_report").read_text())
    if not as_json and details:
        typer.echo("  requirement results:")
        for r in rep["requirements"]:
            typer.echo(f"    {r['id']:<7} {r['status']:<15} {r['title'][:60]}")


@app.command()
def batch(inputs: list[Path] = typer.Argument(..., help="PDF files and/or directories"),
          pipeline: str = typer.Option("auto", "--pipeline", "-p"), concurrency: int = typer.Option(2),
          as_json: bool = typer.Option(False, "--json"),
          details: bool = typer.Option(False, "--details", help="technical table with run IDs and internal counts")):
    """Batch-process many PDFs through the job queue (process-isolated workers)."""
    _setup_logging(False)
    from pdfa11y.workers.worker import drain
    svc = _svc()
    files = []
    for p in inputs:
        files.extend(sorted(p.rglob("*.pdf")) if p.is_dir() else [p])
    doc_ids = [svc.ingest(f).id for f in files]
    sources: dict[str, list[Path]] = {}
    for d, f in zip(doc_ids, files):
        sources.setdefault(d, []).append(f)
    started = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    job, runs = svc.submit("batch", doc_ids, [pipeline])
    typer.echo(f"{len(runs)} Datei{'en' if len(runs) != 1 else ''} werden verarbeitet, {concurrency} gleichzeitig "
               f"(Verfahren: {pipeline}) …", err=not details)
    if details:
        typer.echo(f"job {job.id}: {len(runs)} runs queued; executing with {concurrency} workers ...")
    names = {d: fs[0].name for d, fs in sources.items()}
    import time as _time
    t_batch = _time.monotonic()
    _drain_with_progress(svc, job.id, names, concurrency)
    batch_s = _time.monotonic() - t_batch
    j = svc.get_job(job.id)
    auto = _auto_out_dir()
    if auto is not None:
        dest = auto / f"batch_{started}"
        n = 0
        for r in j["runs"]:
            for src in sources.get(r["document_id"], []):
                n += _publish_pdf(svc, r["id"], src, dest) is not None
        if n and not as_json and details:
            typer.echo(f"remediated PDFs ({n}) in {dest}")
    if as_json:
        typer.echo(json.dumps(j, indent=1, default=str))
        return
    if not details:
        from pdfa11y.cli_text import batch_table_lines
        errors = {r["id"]: r.get("error") for r in j["runs"]}
        rows = [{**row, "error": errors.get(row["run_id"])} for row in svc.compare_runs([r["id"] for r in j["runs"]])]
        for line in batch_table_lines(rows, batch_s):
            typer.echo(line)
        if auto is not None and n:
            typer.echo(f"Überarbeitete PDFs ({n}): {dest}")
        return
    typer.echo(f"job {job.id} status={j['status']}")
    for row in svc.compare_runs([r["id"] for r in j["runs"]]):
        typer.echo(f"  {row['run_id']} {row['filename']:<24} {row['status']:<11} route={row['route']} "
                   f"pass={row['requirements_pass']} fail={row['requirements_fail']} vera_failed={row['verapdf_failed_rules']} "
                   f"ua_claim={row['conformance_claimed']} pdfeval_T={row['pdfeval_T']} {row['duration_s']}s")


def _last_stage(svc, run_id: str) -> Optional[str]:
    """Last finished stage of a running run, read from its snapshot files (stages reach the database only at the end)."""
    snaps = svc.settings.storage_dir / "runs" / run_id / "snapshots"
    try:
        files = sorted(p.stem for p in snaps.glob("*.json"))
    except OSError:
        return None
    return files[-1].split("_", 2)[-1] if files else None


def _mmss(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def _execute_with_progress(svc, run_id: str, name: str, heartbeat_s: float = 60.0):
    """Executes one run in this process and prints the progress lines of ``batch`` to stderr: start, every
    ``heartbeat_s`` the elapsed time with the last finished stage, and the end."""
    import threading
    import time
    from pdfa11y.cli_text import RUN_STATUS, mmss
    t0 = time.monotonic()
    stop = threading.Event()
    typer.echo(f"[Start 1/1] {name}", err=True)

    def beat() -> None:
        while not stop.wait(heartbeat_s):
            stage = _last_stage(svc, run_id)
            el = _mmss(time.monotonic() - t0)
            typer.echo(f"  … 0/1 fertig nach {el} min; in Arbeit: {name} (seit {el}"
                       + (f", zuletzt fertig: {stage}" if stage else "") + ")", err=True)

    th = threading.Thread(target=beat, daemon=True, name="pdfa11y-progress")
    th.start()
    try:
        rs = svc.execute_run(run_id)
    finally:
        stop.set()
        th.join(1.0)
    dur = time.monotonic() - t0
    typer.echo(f"[fertig 1/1] {name}: {RUN_STATUS.get(rs.status, rs.status)}, {mmss(dur)}"
               + (f" ({rs.error[:120]})" if rs.error else ""), err=True)
    typer.echo(f"[1/1 fertig nach {_mmss(dur)} min]", err=True)
    return rs


def _drain_with_progress(svc, job_id: str, names: dict[str, str], concurrency: int, poll_s: float = 2.0,
                         heartbeat_s: float = 60.0) -> None:
    """Runs the queue like ``drain`` and prints to stderr which PDF starts and finishes ("[start 2/14] …",
    "[done 3/14] …") plus, every ``heartbeat_s``, the running PDFs with their last finished stage."""
    import threading
    import time
    from pdfa11y.workers.worker import drain
    t = threading.Thread(target=drain, args=(svc, concurrency), daemon=True, name="pdfa11y-drain")
    t0 = time.monotonic()
    t.start()
    total = len(svc.get_job(job_id)["runs"])
    started: dict[str, float] = {}
    done: set[str] = set()
    last_beat = time.monotonic()

    def poll() -> None:
        nonlocal last_beat
        for r in svc.get_job(job_id)["runs"]:
            rid, st, name = r["id"], r["status"], names.get(r["document_id"], r["document_id"])
            if st != "queued" and rid not in started:
                started[rid] = time.monotonic()
                typer.echo(f"[Start {len(started)}/{total}] {name}", err=True)
            if st not in ("queued", "running") and rid not in done:
                done.add(rid)
                from pdfa11y.cli_text import RUN_STATUS, mmss
                dur = mmss(r["duration_s"] if r.get("duration_s") is not None else time.monotonic() - started[rid])
                typer.echo(f"[fertig {len(done)}/{total}] {name}: {RUN_STATUS.get(st, st)}, {dur}"
                           + (f" ({r['error'][:120]})" if r.get("error") else ""), err=True)
        if time.monotonic() - last_beat >= heartbeat_s:
            last_beat = time.monotonic()
            running = [rid for rid in started if rid not in done]
            if running:
                rows = {r["id"]: r for r in svc.get_job(job_id)["runs"]}
                parts = []
                for rid in running:
                    stage = _last_stage(svc, rid)
                    parts.append(f"{names.get(rows[rid]['document_id'], rid)} (seit {_mmss(time.monotonic() - started[rid])}"
                                 + (f", zuletzt fertig: {stage}" if stage else "") + ")")
                typer.echo(f"  … {len(done)}/{total} fertig nach {_mmss(time.monotonic() - t0)} min; in Arbeit: "
                           + "; ".join(parts), err=True)

    while t.is_alive():
        t.join(poll_s)
        poll()
    poll()
    # runs of this job that another worker took from the shared queue (e.g. the embedded worker of a running
    # `pdfa11y serve`) are still running: wait for them, so that the summary below is complete
    while any(r["status"] == "running" for r in svc.get_job(job_id)["runs"]):
        time.sleep(poll_s)
        poll()
    typer.echo(f"[{len(done)}/{total} fertig nach {_mmss(time.monotonic() - t0)} min]", err=True)


@app.command()
def compare(file: Path = typer.Argument(..., exists=True, dir_okay=False),
            pipelines: str = typer.Option("baseline,auto,hybrid,image_first", "--pipelines"),
            concurrency: int = typer.Option(2), gt_manifest: Optional[Path] = typer.Option(None),
            out: Optional[Path] = typer.Option(None, "--out", "-o", help="write comparison.csv/json here")):
    """Run several pipeline configurations on the same input and compare them."""
    _setup_logging(False)
    from pdfa11y.workers.worker import drain
    svc = _svc()
    doc = svc.ingest(file)
    opts: dict = {}
    gt = _gt_for(file, gt_manifest)
    if gt:
        opts["ground_truth"] = gt
    job, runs = svc.submit("compare", [doc.id], [p.strip() for p in pipelines.split(",") if p.strip()], opts)
    drain(svc, concurrency)
    rows = svc.compare_runs([r.id for r in runs])
    for row in rows:
        typer.echo(json.dumps(row, default=str))
    if out:
        import csv
        out.mkdir(parents=True, exist_ok=True)
        (out / "comparison.json").write_text(json.dumps(rows, indent=1, default=str))
        with open(out / "comparison.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)


@app.command()
def rerun(run_id: str, from_stage: str = typer.Option(..., "--from-stage", help="stage whose snapshot is reused"),
          pipeline: Optional[str] = typer.Option(None), ir: Optional[Path] = typer.Option(None, help="edited IR JSON"),
          out: Optional[Path] = typer.Option(None, "--out", "-o"), as_json: bool = typer.Option(False, "--json")):
    """Re-run the stages after FROM_STAGE using the cached IR of a previous run (optionally edited)."""
    _setup_logging(False)
    svc = _svc()
    run = svc.rerun(run_id, from_stage, pipeline, str(ir.resolve()) if ir else None)
    rs = svc.execute_run(run.id)
    _print_summary(svc, rs, out, as_json)


@app.command()
def show(run_or_job: str, as_json: bool = typer.Option(True, "--json/--text")):
    """Show run or job status, stages, decisions, artifacts."""
    svc = _svc()
    data = svc.get_job(run_or_job) if run_or_job.startswith("job-") else svc.get_run(run_or_job)
    typer.echo(json.dumps(data, indent=1, default=str))


@app.command()
def inspect(file: Path = typer.Argument(..., exists=True, dir_okay=False), as_json: bool = typer.Option(False, "--json")):
    """Print the structure tree of a PDF with the text behind every MCID."""
    from pdfa11y.devtools.inspect import render_tree, structure_tree
    info = structure_tree(file)
    typer.echo(json.dumps(info, indent=1) if as_json else render_tree(info))


@app.command()
def capabilities():
    """Report external capabilities (veraPDF, Tesseract, AI providers) and adapters."""
    from pdfa11y.infrastructure.capabilities import capabilities_report
    from pdfa11y.pipeline.registry import adapter_catalogue
    typer.echo(json.dumps({"capabilities": capabilities_report(),
                           "adapters": [{k: v for k, v in a.items() if k != "params_schema"} for a in adapter_catalogue()]},
                          indent=1, default=str))


@pipelines_app.command("list")
def pipelines_list():
    from pdfa11y.pipeline.config import list_pipeline_files, load_pipeline
    from pdfa11y.pipeline.registry import validate_pipeline
    for name in list_pipeline_files():
        cfg = load_pipeline(name)
        issues = validate_pipeline(cfg)
        errs = [i.message for i in issues if i.level == "error"]
        warns = [i.message for i in issues if i.level == "warning"]
        state = "INVALID" if errs else ("runnable" if not warns else "runnable (optional parts unavailable)")
        if errs and all("missing capabilities" in e for e in errs):
            state = "unavailable here: " + "; ".join(errs)
        typer.echo(f"{name:<14} [{cfg.strategy:<16}] {state}")
        for w in warns:
            typer.echo(f"{'':16}warning: {w}")


@pipelines_app.command("validate")
def pipelines_validate(file: Path):
    from pdfa11y.pipeline.config import load_pipeline
    from pdfa11y.pipeline.registry import validate_pipeline
    try:
        cfg = load_pipeline(str(file))
    except Exception as exc:
        typer.echo(f"INVALID: {exc}")
        raise typer.Exit(1)
    issues = validate_pipeline(cfg)
    for i in issues:
        typer.echo(f"{i.level}: step {i.step} {i.adapter}: {i.message}")
    if any(i.level == "error" for i in issues):
        raise typer.Exit(1)
    typer.echo(f"OK: {cfg.name} ({len(cfg.steps)} steps, hash {cfg.config_hash()})")


@ir_app.command("show")
def ir_show(ir_file: Path, elements: bool = typer.Option(True)):
    from pdfa11y.ir.io import load_ir
    ir = load_ir(ir_file)
    typer.echo(f"IR {ir.ir_id} schema {ir.schema_version}  source={ir.source.filename}  pages={len(ir.pages)}")
    for d in ir.decisions:
        typer.echo(f"  decision [{d.stage}] {d.rule}: {d.outcome} - {d.reason}")
    if elements:
        for el, depth in ir.walk():
            typer.echo("  " * (depth + 1) + f"{el.role.value} {el.id} {el.text[:60]!r}" + (f" alt={el.alt[:50]!r}" if el.alt else ""))


@ir_app.command("set")
def ir_set(ir_file: Path, element_id: str, role: Optional[str] = typer.Option(None), alt: Optional[str] = typer.Option(None),
           lang: Optional[str] = typer.Option(None), out: Optional[Path] = typer.Option(None, "--out", "-o")):
    """Edit an element (role / alt / lang) in an IR JSON file; records provenance."""
    from pdfa11y.ir.io import load_ir, save_ir
    from pdfa11y.ir.models import Provenance, Role
    from pdfa11y.ir.validation import validate_ir
    ir = load_ir(ir_file)
    if element_id not in ir.elements:
        typer.echo(f"unknown element {element_id}")
        raise typer.Exit(1)
    el = ir.elements[element_id]
    if role:
        el.role = Role(role)
        el.heading_level = el.role.heading_level
    if alt is not None:
        el.alt = alt
        el.attributes["alt_source"] = "manual"
    if lang:
        el.lang = lang
    el.provenance.append(Provenance(stage="review", adapter="cli:ir-set", method="manual-edit"))
    v = validate_ir(ir)
    if not v.ok:
        typer.echo("edit produces invalid IR: " + "; ".join(v.errors[:5]))
        raise typer.Exit(1)
    target = out or ir_file
    save_ir(ir, target)
    typer.echo(f"updated {element_id} -> {target}")


@exp_app.command("run")
def experiment_run(spec: Path = typer.Argument(..., exists=True), out: Optional[Path] = typer.Option(None, "--out", "-o")):
    _setup_logging(False)
    from pdfa11y.application.experiments import run_experiment
    res = run_experiment(_svc(), spec, out)
    typer.echo(json.dumps({k: v for k, v in res.items() if k != "summary"}, indent=1))
    typer.echo(json.dumps(res["summary"]["by_pipeline"], indent=1))


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000, workers: Optional[int] = None):
    """Start the REST API (with an embedded worker pool unless PDFA11Y_EMBEDDED_WORKER=false)."""
    import uvicorn
    if workers:
        import os
        os.environ["PDFA11Y_WORKER_CONCURRENCY"] = str(workers)
    uvicorn.run("pdfa11y.api.app:create_app", factory=True, host=host, port=port, log_level="info")


@app.command()
def worker(concurrency: int = typer.Option(2)):
    """Run a standalone worker process polling the run queue."""
    _setup_logging(True)
    from pdfa11y.workers.worker import WorkerPool, recover_stale
    svc = _svc()
    recover_stale(svc.db, svc.settings.run_timeout_s + 120)
    pool = WorkerPool(svc.db, concurrency, svc.settings.run_timeout_s, svc.mark_failed)
    pool.start()
    typer.echo(f"worker {pool.name} started ({concurrency} slots); Ctrl+C to stop")
    try:
        pool.join()
    except KeyboardInterrupt:
        pool.stop()


@app.command()
def fixtures(out: Path = typer.Option(Path("fixtures"), "--out")):
    """Generate the synthetic pilot and held-out evaluation fixtures (needs the dev group: reportlab)."""
    from pdfa11y.devtools.fixtures import generate_all
    man = generate_all(out)
    typer.echo(f"generated {len(man)} fixtures in {out}")


@app.command()
def cleanup(older_than_days: float = typer.Option(14.0)):
    """Delete run directories older than N days (database rows are kept)."""
    svc = _svc()
    n = svc.storage.cleanup(older_than_days * 86400)
    typer.echo(f"removed {n} run directories")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(app())


# API keys


@keys_app.command("create")
def keys_create(name: str = typer.Option(..., "--name", help="who the key is for"),
                admin: bool = typer.Option(False, help="full access (all documents, pipelines, experiments)"),
                allow_ai: bool = typer.Option(True, "--allow-ai/--no-ai",
                                              help="GenAI pipelines/evaluation (costs credits); on by default"),
                pipelines: str = typer.Option("", help="comma-separated allowed pipelines (default: auto, baseline, "
                                                       "hybrid, preserve, fix_metadata, evaluate)"),
                runs_per_day: int = typer.Option(50), max_pages: int = typer.Option(100),
                requests_per_minute: int = typer.Option(60),
                days: int = typer.Option(0, help="valid for N days (0 = no expiry)")):
    """Create a key. The key is printed once; only its hash is stored."""
    from datetime import timedelta
    from pdfa11y.api.auth import KeyStore
    from pdfa11y.infrastructure.db import now
    k, plain = KeyStore(_svc().db).create(
        name, admin=admin, allow_ai=allow_ai, pipelines=[p.strip() for p in pipelines.split(",") if p.strip()],
        runs_per_day=runs_per_day, max_pages=max_pages, requests_per_minute=requests_per_minute,
        expires=now() + timedelta(days=days) if days else None)
    typer.echo(f"id:  {k.id}\nkey: {plain}\n(shown only once - store it safely)")


@keys_app.command("list")
def keys_list():
    """All keys (without secrets)."""
    from pdfa11y.api.auth import DEFAULT_PIPELINES, KeyStore
    for k in KeyStore(_svc().db).list():
        state = "revoked" if k.revoked else ("expired" if k.expires and k.expires < datetime.utcnow() else "active")
        typer.echo(f"{k.id}  {k.prefix}...  {state:<8} {'admin' if k.admin else 'user ':<5} ai={k.allow_ai!s:<5} "
                   f"runs/day={k.runs_per_day} pages={k.max_pages} rpm={k.requests_per_minute} "
                   f"pipelines={','.join(k.pipelines or DEFAULT_PIPELINES)} last_used={k.last_used}  {k.name}")


@keys_app.command("revoke")
def keys_revoke(key_id: str = typer.Argument(...)):
    """Revoke a key immediately."""
    from pdfa11y.api.auth import KeyStore
    ok = KeyStore(_svc().db).revoke(key_id)
    typer.echo("revoked" if ok else "unknown key id")
    raise typer.Exit(0 if ok else 1)
