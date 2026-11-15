"""Validation-stage adapters (evaluation is separate from generation).

Each adapter appends CheckResults to ``ctx.shared['checks']`` and method
metadata to ``ctx.shared['methods']``; the engine aggregates them into the
EvaluationReport.  The target PDF is ``ctx.output_pdf`` if a write stage ran,
otherwise the input PDF (evaluation-only runs).
"""

from __future__ import annotations

import json
import time
from typing import Any, Literal, Optional

from pdfa11y.adapters.validation.checks import CheckStatus
from pdfa11y.adapters.validation.ground_truth import compare
from pdfa11y.adapters.validation.structural import run_structural_checks
from pdfa11y.adapters.validation.verapdf import discover, run_verapdf, to_checks
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus


def target_pdf(ctx):
    return ctx.output_pdf or ctx.working_pdf


def _record(ctx, method: str, checks: list, meta: dict[str, Any]) -> None:
    ctx.shared.setdefault("checks", []).extend(checks)
    ctx.shared.setdefault("methods", {})[method] = meta


class StructuralParams(AdapterParams):
    pass


class StructuralValidator(StageAdapter):
    name = "structural_checks"
    stage = Stage.VALIDATE
    version = "1.0"
    description = "Independent pikepdf checks of tagged-PDF invariants (tree, MCID/ParentTree, artifacts, alt, lang, ...)."
    Params = StructuralParams

    def run(self, ir, ctx, params) -> StageResult:  # type: ignore[override]
        t0 = time.monotonic()
        checks = run_structural_checks(target_pdf(ctx))
        dt = round(time.monotonic() - t0, 3)
        _record(ctx, "structural", checks, {"ran": True, "version": self.version, "duration_s": dt,
                                            "target": str(target_pdf(ctx).name)})
        fails = sum(c.status == CheckStatus.FAIL for c in checks)
        return StageResult(ir=ir, status=StageStatus.OK, summary=f"{len(checks)} checks, {fails} failed",
                           counts={"checks": len(checks), "failed": fails})


class VeraPDFParams(AdapterParams):
    profile: Literal["auto", "ua1", "ua2", "wt1a", "wt1r"] = "auto"
    timeout_s: int = 600
    max_failures_displayed: int = 20
    # reuse the conformance gate's veraPDF run when it validated byte-identical bytes with the same profile
    reuse_gate_run: bool = True


GATE_MAX_FAILURES = 20  # max_failures_displayed of the conformance gate's run (run_verapdf default)


def _sha256(path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _reusable_gate_run(ctx, pdf, params: "VeraPDFParams", version: str):
    """The gate's run for exactly this file, profile and failure limit, or None (then veraPDF runs again)."""
    import copy
    import dataclasses
    from pdfa11y.adapters.validation.verapdf import choose_profile
    cached = ctx.shared.get("verapdf_gate_run")
    if not params.reuse_gate_run or not cached or params.max_failures_displayed != cached["max_failures"]:
        return None
    info = discover(ctx.settings.verapdf_bin)
    if not info.available or info.version != cached["run"].version:
        return None
    flavour, reason = choose_profile(params.profile, version, info)
    if flavour is None or flavour != cached["run"].profile or _sha256(pdf) != cached["sha256"]:
        return None
    raw = copy.deepcopy(cached["run"].raw)
    try:  # the gate validated the candidate file before it was moved to the output path
        raw["report"]["jobs"][0]["itemDetails"]["name"] = str(pdf)
    except (KeyError, IndexError, TypeError):
        return None
    return dataclasses.replace(cached["run"], profile_reason=reason, raw=raw)


class VeraPDFValidator(StageAdapter):
    name = "verapdf"
    stage = Stage.VALIDATE
    version = "1.0"
    description = "External veraPDF validation with explicit PDF/UA-1, PDF/UA-2 or WTPDF profile."
    requires = ("verapdf",)
    Params = VeraPDFParams

    def run(self, ir, ctx, params: VeraPDFParams) -> StageResult:  # type: ignore[override]
        pdf = target_pdf(ctx)
        version = _pdf_version(pdf)
        run = _reusable_gate_run(ctx, pdf, params, version)
        reused = run is not None
        if run is None:
            run = run_verapdf(pdf, params.profile, version, ctx.settings.verapdf_bin, params.timeout_s,
                              params.max_failures_displayed)
        checks = to_checks(run)
        meta = run.summary()
        meta["duration_s"] = run.duration_s
        if reused:
            meta["reused_from"] = "conformance_gate (same SHA-256, profile and veraPDF version)"
        _record(ctx, "verapdf", checks, meta)
        artifacts = {}
        if run.raw is not None:
            p = ctx.path("verapdf_report.json")
            p.write_text(json.dumps(run.raw, indent=1), encoding="utf-8")
            artifacts["verapdf_report"] = p
        if not run.ran:
            return StageResult(ir=ir, status=StageStatus.UNAVAILABLE, summary=f"veraPDF not run: {run.error}",
                               artifacts=artifacts)
        return StageResult(ir=ir, status=StageStatus.OK, artifacts=artifacts,
                           summary=f"profile={run.profile} compliant={run.compliant} failed_rules={run.failed_rules}"
                                   + (" (gate run reused)" if reused else ""),
                           counts={"failed_rules": run.failed_rules, "passed_rules": run.passed_rules})


class GroundTruthParams(AdapterParams):
    required: bool = False


class GroundTruthValidator(StageAdapter):
    name = "ground_truth"
    stage = Stage.VALIDATE
    version = "1.0"
    description = "Compares the output structure with dataset ground truth (headings, order, language, counts)."
    Params = GroundTruthParams

    def run(self, ir, ctx, params: GroundTruthParams) -> StageResult:  # type: ignore[override]
        gt = ctx.shared.get("ground_truth")
        if not gt:
            _record(ctx, "ground_truth", [], {"ran": False, "reason": "no ground truth for this document"})
            return StageResult(ir=ir, status=StageStatus.SKIPPED, summary="no ground truth available")
        checks = compare(target_pdf(ctx), gt)
        _record(ctx, "ground_truth", checks, {"ran": True, "fields": sorted(gt)})
        fails = sum(c.status == CheckStatus.FAIL for c in checks)
        return StageResult(ir=ir, status=StageStatus.OK, summary=f"{len(checks)} GT checks, {fails} failed")


def _pdf_version(path) -> str:
    import pikepdf
    with pikepdf.open(path) as pdf:
        return str(pdf.pdf_version)


# ---------------------------------------------------------------------------
# Conformance gate (write stage): identification only with validation evidence
# ---------------------------------------------------------------------------


class ConformanceGateParams(AdapterParams):
    claim: Literal["evidence_gated", "never"] = "evidence_gated"
    profile: Literal["auto", "ua1", "ua2"] = "auto"  # auto: ua2 for a PDF 2.0 output, ua1 otherwise


class ConformanceGate(StageAdapter):
    name = "conformance_gate"
    stage = Stage.WRITE
    version = "1.0"
    description = ("Adds the PDF/UA identification (part 1, or part 2 rev 2024 for PDF 2.0) to a candidate copy and keeps "
                   "it only if veraPDF (ua1 / ua2) reports full compliance for that exact file; otherwise no conformance "
                   "metadata is written.")
    requires = ()  # degrades to 'no claim' when veraPDF is missing
    Params = ConformanceGateParams

    def run(self, ir, ctx, params: ConformanceGateParams) -> StageResult:  # type: ignore[override]
        import shutil
        import pikepdf
        out = ctx.output_pdf
        if out is None:
            return StageResult(ir=ir, status=StageStatus.SKIPPED, summary="no output PDF to gate")
        with pikepdf.open(out) as _p:
            out_version = str(_p.pdf_version)
        profile = params.profile if params.profile != "auto" else ("ua2" if out_version.startswith("2") else "ua1")
        part = "2" if profile == "ua2" else "1"
        claim: dict[str, Any] = {"claimed": False, "policy": params.claim, "profile": profile, "part": part}
        if params.claim == "never":
            claim["reason"] = "policy=never"
        elif not discover(ctx.settings.verapdf_bin).available:
            claim["reason"] = "veraPDF unavailable: no evidence, no claim"
        else:
            cand = ctx.path("candidate_pdfua.pdf")
            with pikepdf.open(out) as pdf:
                with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
                    meta["pdfuaid:part"] = part
                    if part == "2":
                        meta["pdfuaid:rev"] = "2024"
                pdf.save(cand)
            run = run_verapdf(cand, profile, out_version, ctx.settings.verapdf_bin,
                              max_failures_displayed=GATE_MAX_FAILURES)
            claim["candidate_validation"] = run.summary()
            if run.ran and run.compliant:
                digest = _sha256(cand)
                shutil.move(str(cand), str(out))
                if run.raw is not None:
                    ctx.shared["verapdf_gate_run"] = {"sha256": digest, "run": run, "max_failures": GATE_MAX_FAILURES}
                claim["claimed"] = True
                claim["reason"] = (f"veraPDF {run.version} {run.profile}: 0 failed rules for the identified file. "
                                   "Covers machine-checkable rules only (not alt-text quality or reading order).")
            else:
                cand.unlink(missing_ok=True)
                remaining = [f"{f.get('clause')}-{f.get('testNumber')}" for f in run.failures]
                claim["reason"] = "candidate not compliant; identification withheld" if run.ran else f"validation not run: {run.error}"
                claim["blocking_rules"] = remaining
        if ir is not None:
            ir.stage_state["conformance"] = claim
        ctx.shared["conformance_claim"] = claim
        return StageResult(ir=ir, status=StageStatus.OK, outputs={"conformance": claim},
                           summary=f"PDF/UA-{part} identification {'ADDED' if claim['claimed'] else 'withheld'}: {claim.get('reason')}")


_ = Optional
