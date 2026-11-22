"""Pipeline execution engine.

Responsibilities: evaluate step conditions, check capabilities, run adapters
with fallbacks, cache expensive intermediate IRs, snapshot the IR after each
stage (for reruns / stage isolation), record per-stage timing and status, and
route ``auto`` pipelines.  The engine never substitutes a method silently: a
fallback is always recorded as a Decision and in the stage record.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import time
import traceback
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from pdfa11y.ir.io import ir_from_json, ir_to_json, load_ir, save_ir
from pdfa11y.ir.models import DocumentIR, Severity, Transformation, utcnow
from pdfa11y.ir.validation import validate_ir
from pdfa11y.pipeline.config import PipelineConfig, StepConfig, load_pipeline
from pdfa11y.pipeline.context import StageContext
from pdfa11y.pipeline.registry import get_adapter, missing_capabilities
from pdfa11y.ports.stage import AdapterUnavailable, Stage, StageResult, StageStatus

log = logging.getLogger("pdfa11y.engine")


@dataclass
class StageRecord:
    index: int
    stage: str
    adapter: str
    adapter_version: str
    status: str
    started: str
    finished: str
    duration_s: float
    summary: str = ""
    cache_hit: bool = False
    params: dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    fallback_from: Optional[str] = None
    counts: dict[str, Any] = field(default_factory=dict)
    usage: dict[str, Any] = field(default_factory=dict)
    artifacts: dict[str, str] = field(default_factory=dict)
    snapshot: Optional[str] = None


@dataclass
class RunOutcome:
    status: str  # succeeded | partial | failed | unavailable
    pipeline: str
    pipeline_hash: str
    stages: list[StageRecord]
    ir: Optional[DocumentIR]
    output_pdf: Optional[Path]
    artifacts: dict[str, str]
    route: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    shared: dict[str, Any] = field(default_factory=dict)
    duration_s: float = 0.0

    def stage_dicts(self) -> list[dict[str, Any]]:
        return [asdict(s) for s in self.stages]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_CODE_HASH: Optional[str] = None


def _code_hash() -> str:
    """Hash of the package source: cached stage outputs are invalidated by any code change."""
    global _CODE_HASH
    if _CODE_HASH is None:
        pkg = Path(__file__).resolve().parents[1]
        h = hashlib.sha256()
        for p in sorted(pkg.rglob("*.py")):
            if "__pycache__" not in p.parts:
                h.update(p.read_bytes())
        _CODE_HASH = h.hexdigest()[:16]
    return _CODE_HASH


def _params_hash(adapter_name: str, version: str, params: dict) -> str:
    return hashlib.sha256(json.dumps([adapter_name, version, params, _code_hash()], sort_keys=True,
                                     default=str).encode()).hexdigest()[:16]


class Engine:
    def __init__(self, cache_dir: Optional[Path] = None, progress: Optional[Callable[[StageRecord], None]] = None):
        self.cache_dir = cache_dir
        self.progress = progress

    # ------------------------------------------------------------------
    def run(self, cfg: PipelineConfig, ctx: StageContext, start_ir: Optional[DocumentIR] = None,
            start_after: Optional[Stage] = None, skip_stages: Optional[set[Stage]] = None,
            only_stages: Optional[set[Stage]] = None) -> RunOutcome:
        t_run = time.monotonic()
        ctx.pipeline_name = cfg.name
        records: list[StageRecord] = []
        artifacts: dict[str, str] = {}
        ir = start_ir
        route_info = None
        status = "succeeded"
        error = None
        steps = list(cfg.steps)
        source_sha = _sha256(ctx.source_pdf)
        upstream_key = source_sha
        if start_ir is not None:
            upstream_key = hashlib.sha256(ir_to_json(start_ir, indent=None).encode()).hexdigest()
        started_index = 0
        if start_after is not None:
            from pdfa11y.ports.stage import STAGE_ORDER
            limit = STAGE_ORDER.index(start_after)
            steps = [s for s in steps if STAGE_ORDER.index(s.stage) > limit]
        try:
            i = 0
            while i < len(steps):
                step = steps[i]
                if skip_stages and step.stage in skip_stages or only_stages and step.stage not in only_stages:
                    i += 1
                    continue
                # an optional step that crashes must not take the run down - nor leave a half-changed IR behind
                before = ir.model_copy(deep=True) if step.optional and ir is not None else None
                key_before, pdf_before = upstream_key, ctx.working_pdf
                rec, ir, upstream_key = self._run_step(started_index + i, step, cfg, ctx, ir, upstream_key, artifacts)
                records.append(rec)
                if self.progress:
                    self.progress(rec)
                if rec.status == StageStatus.FAILED.value and before is not None:
                    ir, upstream_key, ctx.working_pdf = before, key_before, pdf_before
                    ir.add_issue(f"{step.stage.value}.optional_failed", f"optional step {step.adapter} failed and was "
                                 f"skipped: {(rec.error or '')[:300]}", Severity.WARNING, stage=step.stage.value)
                    if status == "succeeded":
                        status = "partial"
                    i += 1
                    continue
                if rec.status == StageStatus.FAILED.value:
                    status = "failed"
                    error = rec.error
                    break
                if rec.status == StageStatus.UNAVAILABLE.value and not step.optional:
                    status = "unavailable"
                    error = rec.error or rec.summary
                    break
                if rec.status in (StageStatus.PARTIAL.value, StageStatus.UNAVAILABLE.value) and status == "succeeded":
                    status = "partial"
                # auto routing after the prelude (end of layout stage)
                if cfg.kind == "auto" and step.stage == Stage.LAYOUT and (i + 1 == len(steps) or steps[i + 1].stage != Stage.LAYOUT):
                    from pdfa11y.pipeline.router import select_route
                    assert ir is not None and cfg.router is not None
                    d = select_route(ir, cfg.router, ctx.settings.allow_external_ai)
                    ir.add_decision(stage="route", rule=d.rule, outcome=d.pipeline, reason=d.reason, features=d.features,
                                    alternatives=sorted(set(cfg.router.routes.values())), fallback=d.fallback_from is not None)
                    if d.fallback_from:
                        ir.add_decision(stage="route", rule="fallback", outcome=d.route, fallback=True,
                                        reason=f"preferred route '{d.fallback_from}' unavailable: {d.reason}")
                    route_info = {"route": d.route, "pipeline": d.pipeline, "rule": d.rule, "reason": d.reason,
                                  "fallback_from": d.fallback_from, "features": d.features}
                    sub = load_pipeline(d.pipeline)
                    from pdfa11y.ports.stage import STAGE_ORDER
                    rest = [s for s in sub.steps if STAGE_ORDER.index(s.stage) > STAGE_ORDER.index(Stage.LAYOUT)]
                    steps = steps[: i + 1] + rest
                i += 1
        except Exception as exc:  # engine-level failure: record, never swallow
            status = "failed"
            error = f"{type(exc).__name__}: {exc}"
            log.exception("pipeline failed")
        if ir is not None:
            p = ctx.path("ir.json")
            save_ir(ir, p)
            artifacts["ir"] = str(p)
        return RunOutcome(status=status, pipeline=cfg.name, pipeline_hash=cfg.config_hash(), stages=records, ir=ir,
                          output_pdf=ctx.output_pdf, artifacts=artifacts, route=route_info, error=error,
                          shared=ctx.shared, duration_s=round(time.monotonic() - t_run, 3))

    # ------------------------------------------------------------------
    def _condition(self, when: str, ir: Optional[DocumentIR]) -> tuple[bool, str]:
        if when == "always":
            return True, ""
        if ir is None:
            return True, "no IR yet"
        if when == "needs_ocr":
            pages = [p.index for p in ir.pages if p.features.needs_ocr]
            return bool(pages), f"pages needing OCR: {pages[:20]}"
        if when == "tagged":
            return ir.profile.already_tagged, f"already_tagged={ir.profile.already_tagged}"
        if when == "untagged":
            return not ir.profile.already_tagged, f"already_tagged={ir.profile.already_tagged}"
        if when == "has_figures":
            n = sum(1 for e in ir.elements.values() if e.role.value == "Figure")
            return n > 0, f"figures={n}"
        if when == "has_tables":
            n = sum(1 for e in ir.elements.values() if e.role.value == "Table")
            return n > 0, f"tables={n}"
        if when == "maybe_formulas":
            from pdfa11y.pipeline.router import math_font_chars
            figures = sum(1 for e in ir.elements.values() if e.role.value == "Figure")
            math = math_font_chars(ir)
            if not math:  # D51: also fonts named "...Math..." (e.g. TeXCMMathsSymbols), which MATH_FONT_RE leaves out
                math = sum(len(s.text) for p in ir.pages for s in p.spans if "math" in (s.font_name or "").lower())
            return figures > 0 or math > 0, f"figures={figures}, math_font_chars={math}"
        if when == "complex":
            return ir.profile.complexity == "complex", f"complexity={ir.profile.complexity}"
        return True, ""

    def _run_step(self, idx: int, step: StepConfig, cfg: PipelineConfig, ctx: StageContext,
                  ir: Optional[DocumentIR], upstream_key: str, artifacts: dict[str, str]):
        started = utcnow()
        t0 = time.monotonic()
        ok, why = self._condition(step.when, ir)
        if not ok:
            rec = StageRecord(idx, step.stage.value, step.adapter, "-", StageStatus.SKIPPED.value, started, utcnow(), 0.0,
                              summary=f"condition '{step.when}' false ({why})", params=step.params)
            if ir is not None:
                ir.add_decision(stage=step.stage.value, rule=f"condition.{step.when}", outcome="skipped", reason=why)
            return rec, ir, upstream_key
        candidates = [step.adapter, *step.fallback]
        last_error = None
        fallback_from = None
        for ci, name in enumerate(candidates):
            adapter = get_adapter(name)
            params_raw = step.params if ci == 0 else {}
            params = adapter.parse_params(params_raw)
            miss = missing_capabilities(adapter)
            if miss:
                last_error = f"adapter '{name}' unavailable: missing {miss}"
                if ir is not None:
                    ir.add_decision(stage=step.stage.value, rule="capability", outcome="unavailable", reason=last_error,
                                    fallback=ci + 1 < len(candidates), alternatives=candidates[ci + 1:])
                fallback_from = name
                continue
            phash = _params_hash(name, adapter.version, params.model_dump(mode="json"))
            key = hashlib.sha256(f"{upstream_key}:{step.stage.value}:{phash}".encode()).hexdigest()
            use_cache = (step.cache if step.cache is not None else
                         (cfg.cache.enabled and step.stage in cfg.cache.stages)) and self.cache_dir is not None and \
                        adapter.deterministic
            if use_cache:
                hit = self._cache_get(key, ctx)
                if hit is not None:
                    ir2 = hit
                    rec = StageRecord(idx, step.stage.value, name, adapter.version, StageStatus.OK.value, started, utcnow(),
                                      round(time.monotonic() - t0, 3), summary="cache hit (stage output reused)",
                                      cache_hit=True, params=params.model_dump(mode="json"),
                                      fallback_from=fallback_from if ci else None)
                    ir2.history.append(Transformation(stage=step.stage.value, adapter=name, adapter_version=adapter.version,
                                                      summary="cache hit", started=started, finished=rec.finished,
                                                      duration_s=rec.duration_s, cache_hit=True, params_hash=phash))
                    rec.snapshot = self._snapshot(ctx, idx, step, name, ir2)
                    return rec, ir2, key
            try:
                res: StageResult = adapter.run(ir, ctx, params)
            except AdapterUnavailable as exc:
                last_error = f"{name}: {exc}"
                if ir is not None:
                    ir.add_decision(stage=step.stage.value, rule="adapter_unavailable", outcome="unavailable",
                                    reason=last_error, fallback=ci + 1 < len(candidates))
                fallback_from = name
                continue
            except Exception as exc:
                tb = traceback.format_exc(limit=6)
                log.error("stage %s/%s failed: %s", step.stage.value, name, exc)
                if ci + 1 < len(candidates):  # a crash falls back like a missing tool; nothing was committed to ir
                    last_error = f"{name}: {type(exc).__name__}: {exc}"
                    if ir is not None:
                        ir.add_decision(stage=step.stage.value, rule="adapter_crashed", outcome="fallback", reason=last_error[:300],
                                        fallback=True, alternatives=candidates[ci + 1:])
                    fallback_from = name
                    continue
                rec = StageRecord(idx, step.stage.value, name, adapter.version, StageStatus.FAILED.value, started, utcnow(),
                                  round(time.monotonic() - t0, 3), error=f"{type(exc).__name__}: {exc}",
                                  summary=tb[-1500:], params=params.model_dump(mode="json"))
                if ir is not None:
                    ir.add_issue(f"{step.stage.value}.failed", f"{name}: {exc}", Severity.CRITICAL, stage=step.stage.value)
                return rec, ir, key
            dt = round(time.monotonic() - t0, 3)
            new_ir = res.ir if res.ir is not None else ir
            if new_ir is not None and step.stage in (Stage.STRUCTURE, Stage.ENRICH, Stage.LAYOUT):
                v = validate_ir(new_ir)
                if not v.ok:
                    rec = StageRecord(idx, step.stage.value, name, adapter.version, StageStatus.FAILED.value, started,
                                      utcnow(), dt, error="IR validation failed: " + "; ".join(v.errors[:5]),
                                      params=params.model_dump(mode="json"))
                    return rec, new_ir, key
            if new_ir is not None:
                new_ir.history.append(Transformation(stage=step.stage.value, adapter=name, adapter_version=adapter.version,
                                                     summary=res.summary[:500], started=started, finished=utcnow(),
                                                     duration_s=dt, params_hash=phash,
                                                     counts={k: v for k, v in res.counts.items() if isinstance(v, int)}))
            for k, v in res.artifacts.items():
                artifacts[k] = str(v)
            rec = StageRecord(idx, step.stage.value, name, adapter.version, res.status.value, started, utcnow(), dt,
                              summary=res.summary, params=params.model_dump(mode="json"), counts=res.counts,
                              usage=res.usage, artifacts={k: str(v) for k, v in res.artifacts.items()},
                              fallback_from=fallback_from if ci else None)
            if ci and new_ir is not None:
                new_ir.add_decision(stage=step.stage.value, rule="fallback", outcome=name, fallback=True,
                                    reason=f"primary adapter '{step.adapter}' unavailable: {last_error}")
            if res.status == StageStatus.UNAVAILABLE:
                rec.error = res.summary
            if new_ir is not None:
                if use_cache and res.status in (StageStatus.OK, StageStatus.PARTIAL, StageStatus.SKIPPED):
                    self._cache_put(key, new_ir, ctx)
                rec.snapshot = self._snapshot(ctx, idx, step, name, new_ir)
            return rec, new_ir, key
        # no candidate could run
        status = StageStatus.UNAVAILABLE.value
        rec = StageRecord(idx, step.stage.value, step.adapter, "-", status, started, utcnow(),
                          round(time.monotonic() - t0, 3), summary=last_error or "unavailable", error=last_error,
                          params=step.params)
        if ir is not None and step.optional:
            ir.add_issue(f"{step.stage.value}.unavailable", last_error or "unavailable", Severity.WARNING,
                         stage=step.stage.value)
        return rec, ir, upstream_key

    # ------------------------------------------------------------------
    def _snapshot(self, ctx: StageContext, idx: int, step: StepConfig, name: str, ir: DocumentIR) -> str:
        p = ctx.path(f"snapshots/{idx:02d}_{step.stage.value}_{name}.json")
        # the PDF the stages work on at this point (after OCR: the PDF with the text layer); a rerun from this
        # snapshot continues on it. Before 2026-11-16 the value was set once, after saving, so every snapshot named
        # the source PDF and reruns after OCR failed in the writer (L-OPS-16).
        ir.stage_state["working_pdf"] = str(ctx.working_pdf)
        save_ir(ir, p)
        return str(p)

    def _cache_get(self, key: str, ctx: StageContext) -> Optional[DocumentIR]:
        assert self.cache_dir is not None
        p = self.cache_dir / f"{key}.json"
        if not p.exists():
            return None
        try:
            ir = load_ir(p)
        except Exception as exc:
            log.warning("cache entry %s unreadable: %s", key, exc)
            return None
        # D70: the cache is keyed by content; the file name belongs to the run that filled it (possibly another user)
        if ir.source is not None and ctx.shared.get("source_filename"):
            ir.source.filename = ctx.shared["source_filename"]
        wp = ir.stage_state.get("cache.working_pdf")
        if wp:
            cached_pdf = self.cache_dir / wp
            if not cached_pdf.exists():
                return None
            dst = ctx.path("working.pdf")
            shutil.copyfile(cached_pdf, dst)
            ctx.working_pdf = dst
        return ir

    def _cache_put(self, key: str, ir: DocumentIR, ctx: StageContext) -> None:
        assert self.cache_dir is not None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        if ctx.working_pdf is not None and ctx.working_pdf != ctx.source_pdf:
            name = f"{key}.working.pdf"
            shutil.copyfile(ctx.working_pdf, self.cache_dir / name)
            ir.stage_state["cache.working_pdf"] = name
        save_ir(ir, self.cache_dir / f"{key}.json")


def load_snapshot(path: Path) -> DocumentIR:
    return load_ir(path)


_ = ir_from_json
