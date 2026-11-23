"""Evaluationslauf für ein PDF (deterministisch + optional GenAI) und Mehrfachläufe."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any, Optional

from pdfeval import __version__
from pdfeval.catalog import Catalog, ScoringConfig, default_catalog, load_scoring, load_verapdf_mapping
from pdfeval.checks import base as checks_base
from pdfeval.checks import content, interactive, structure, text  # noqa: F401  (register implementations)
from pdfeval.facts import extract
from pdfeval.integrity import check_integrity
from pdfeval.render import Renderer, pdfium_version
from pdfeval.report.model import FindingOut, Report, RequirementResult, RuleResult, SemanticDetail, SemanticItemOut
from pdfeval.scoring import compute, requirement_aggregate
from pdfeval.semantic.engine import TEMPLATE_VERSION, SemanticEngine
from pdfeval.semantic.providers import ProviderUnavailable, build_provider
from pdfeval import verapdf as vp

log = logging.getLogger("pdfeval")
MAX_FINDINGS_NONPASS = 300
MAX_FINDINGS_PASS = 15

# Bewertungsmaßstab nach PDF-Version: PDF 1.x -> PDF/UA-1, PDF 2.0 -> PDF/UA-2. Das andere Profil läuft informativ mit.
STANDARD_PROFILES = {"ua1": ("ua1", "ua2"), "ua2": ("ua2", "wt1a", "wt1r")}
STANDARD_NAMES = {"ua1": "PDF/UA-1 (ISO 14289-1)", "ua2": "PDF/UA-2 (ISO 14289-2, ISO/TS 32005)"}


def standard_for(pdf_version: str, requested: str = "auto") -> str:
    if requested in ("ua1", "ua2"):
        return requested
    return "ua2" if str(pdf_version or "").startswith("2") else "ua1"


# Tiefe der GenAI-Bewertung (Lauf 0 ist in allen Tiefen derselbe Cache-Eintrag; tiefere Läufe ergänzen nur):
#   quick = 1 Lauf je Item, höchstens sampling.max_items_quick Items je Regel;
#   deep  = adaptiv: 1 Lauf, bis zu 3 nur bei Urteilen an der Bestehensgrenze oder niedriger Konfidenz;
#   full  = 3 Läufe je Item (feste Wiederholung, Verhalten von deep bis config 1.1.0; für Validierungen).
SEMANTIC_DEPTHS: dict[str, dict] = {"quick": {"repeats": 1}, "deep": {"repeat_policy": "adaptive"},
                                    "full": {"repeat_policy": "fixed"}}
QUICK_LIMITATION = ("Schnelldurchlauf (--depth quick): 1 GenAI-Lauf je Item und eine kleinere Stichprobe je Regel; die "
                    "Streuung der Modellurteile ist nicht geprüft. Für belastbare Werte --depth deep (adaptiv) oder full.")
DEEP_LIMITATION = ("Adaptive Wiederholung (--depth deep): eindeutige Urteile beruhen auf einem Lauf; nur Urteile an der "
                   "Bestehensgrenze oder mit niedriger Konfidenz wurden wiederholt (Median, Streuungskontrolle).")


DISCLAIMER = ("Der Konformitätsstatus ist eine Aussage dieses Evaluationsframeworks über die 43 synthetisierten Anforderungen. "
              "Er ist KEINE PDF/UA- oder WCAG-Zertifizierung. WCAG 3 ist ein Arbeitsentwurf; Bronze/Silver/Gold werden nicht "
              "als offizielle Stufen verwendet.")
LIMITATIONS = [
    "Deterministische Heuristiken (visuelle Überschriften, Listen, Captions, Mathematikschriften, Abkürzungen) können "
    "Fehlalarme erzeugen; sie sind als 'heuristic' gekennzeichnet.",
    "veraPDF prüft nur maschinell prüfbare Regeln. Bewertet wird nach dem Standard, der zur PDF-Version passt: "
    "PDF 1.x nach PDF/UA-1 (ISO 14289-1), PDF 2.0 nach PDF/UA-2 (ISO 14289-2 mit ISO/TS 32005); das jeweils andere "
    "Profil läuft nur informativ mit (Kennzeichnungsregeln sind keiner Anforderung zugeordnet).",
    "Das Matterhorn Protocol 1.1 (PDF/UA-1) diente als methodische Orientierung.",
    "Reflow, sichtbarer Fokus und Tastaturbedienung hängen vom Viewer ab und werden nur über ihre Voraussetzungen geprüft.",
    "Eingebettete Medien (Untertitel, Audiodeskription, Blitzfrequenz) werden nicht abgespielt oder analysiert.",
    "JavaScript wird statisch analysiert, nicht ausgeführt.",
    "Der Kontrast nutzt die deklarierte Füllfarbe und die häufigste Hintergrundfarbe im gerenderten Glyphenbereich; "
    "Transparenzen, Verläufe und Bildhintergründe können abweichen.",
    "GenAI-Bewertungen sind Modellurteile, keine Ground Truth; Übereinstimmung mit menschlichen Annotationen ist "
    "gesondert zu belegen (reference/).",
    "Q = α·T + (1−α)·S ist kompensatorisch: ein hohes S kann ein schwächeres T ausgleichen (außer bei Blocker- und "
    "Integritätsdeckel). Hauptergebnisse sind T, S (mit seiner Grundlage scores.S_basis) und der Konformitätsstatus; "
    "Q fasst sie nur zusammen.",
    "T zählt Prüfinstanzen gleich: eine einzelne fehlende Bildbeschreibung unter vielen guten senkt T kaum, ist für "
    "Betroffene aber eine Barriere; der Konformitätsstatus (jeder Core-Fail) bildet das ab.",
]


def _versions() -> dict[str, Any]:
    out = {"pdfeval": __version__, "python": sys.version.split()[0], "platform": platform.platform()}
    for pkg in ("pikepdf", "pdfminer.six", "pypdfium2", "numpy", "pydantic", "anthropic", "pillow"):
        try:
            out[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            out[pkg] = None
    out["pdfium"] = pdfium_version()
    info = vp.discover()
    out["verapdf"] = info.get("version") if info.get("available") else None
    import shutil
    import subprocess
    tb = shutil.which("tesseract")
    if tb:
        try:
            out["tesseract"] = subprocess.run([tb, "--version"], capture_output=True, text=True, timeout=30).stdout.split("\n")[0]
        except (OSError, subprocess.SubprocessError):
            out["tesseract"] = "unknown"
    else:
        out["tesseract"] = None
    return out


def _rule_result(rule, findings: list[checks_base.Finding], error: Optional[str] = None) -> RuleResult:
    counts = {k: 0 for k in ("pass", "fail", "not_applicable", "inconclusive")}
    for f in findings:
        counts[f.status] += 1
    if error:
        status = "inconclusive"
    elif counts["fail"]:
        status = "fail"
    elif counts["inconclusive"]:
        status = "inconclusive"
    elif counts["pass"]:
        status = "pass"
    else:
        status = "not_applicable"
    score = round(counts["pass"] / (counts["pass"] + counts["fail"]), 4) if counts["pass"] + counts["fail"] else None
    nonpass = [f for f in findings if f.status != "pass"]
    passes = [f for f in findings if f.status == "pass"]
    kept = nonpass[:MAX_FINDINGS_NONPASS] + passes[:MAX_FINDINGS_PASS]
    return RuleResult(
        rule_id=rule.rule_id, version=rule.version, title=rule.title, test_type=rule.test_type,
        implementation=rule.assessment_logic.implementation, status=status, score=score, instances=counts,
        findings=[FindingOut(status=f.status, message=f.message, method=f.method, page=None if f.page is None else f.page + 1,
                             object=f.obj, element=f.element, evidence=f.evidence, hint=f.hint) for f in kept],
        findings_truncated=len(kept) < len(findings), error=error, references=rule.references.model_dump())


EVIDENCE_NOTE = ("Belegklassen nicht bestandener Regeln: confirmed = deterministisch belegter Fehler (D-Regel oder "
                 "veraPDF, bzw. S-Regel, deren bewertete Items alle deterministisch bewertet wurden); plausible_risk = Fehler "
                 "nach Modellurteil (GenAI-Rubrik); unverified = nicht entscheidbar (inconclusive: Werkzeugfehler, Streuung, "
                 "kein Modell, Injection-Verdacht, unvollständige Stichprobe). Die Klassen ändern keinen Score.")


def evidence_class(r: RuleResult) -> Optional[str]:
    """Belegklasse eines Regelergebnisses (Berichtsschema 1.3); None für pass und not_applicable."""
    if r.status == "inconclusive":
        return "unverified"
    if r.status != "fail":
        return None
    if r.test_type == "D":
        return "confirmed"
    scored = [i for i in (r.semantic.items if r.semantic else []) if i.status == "scored"]
    if scored and all(i.method == "deterministic" for i in scored):
        return "confirmed"
    return "plausible_risk"


def evidence_summary(reqs: list[RequirementResult]) -> dict[str, Any]:
    out: dict[str, Any] = {"confirmed": [], "plausible_risk": [], "unverified": []}
    for q in reqs:
        for r in q.rules:
            if r.evidence_class:
                out[r.evidence_class].append(r.rule_id)
    out["counts"] = {k: len(v) for k, v in out.items()}
    out["note"] = EVIDENCE_NOTE
    return out


def _semantic_result(rule, out) -> RuleResult:
    items = [SemanticItemOut(item_id=i.item_id, page=None if i.page is None else i.page + 1, element=i.element, status=i.status,
                             median=i.median, scores=i.scores, score_range=i.score_range, rationale=i.rationale, evidence=i.evidence,
                             confidence=i.confidence, reason=i.reason, method=i.method, runs=i.runs,
                             borderline=i.borderline) for i in out.items]
    counts = {"pass": 0, "fail": 0, "not_applicable": 0, "inconclusive": sum(1 for i in out.items if i.status == "inconclusive")}
    return RuleResult(
        rule_id=rule.rule_id, version=rule.version, title=rule.title, test_type="S", implementation=f"semantic:{rule.semantic.task}",
        status=out.status, score=out.score, instances=counts, findings=[],
        semantic=SemanticDetail(applicable_items=out.applicable_items, sampled_items=out.sampled_items,
                                coverage=round(out.sampled_items / out.applicable_items, 4) if out.applicable_items else None,
                                items=items, reason=out.reason, critical_items=out.critical_items),
        references=rule.references.model_dump())


def evaluate(pdf: Path, original: Optional[Path] = None, *, provider: Optional[str] = None, model: Optional[str] = None,
             allow_external: bool = False, generator_model: Optional[str] = None, cache_dir: Optional[Path] = None,
             scoring_path: Optional[Path] = None, catalog: Optional[Catalog] = None, use_verapdf: bool = True,
             verapdf_profiles: Optional[tuple[str, ...]] = None, scoring_profiles: Optional[tuple[str, ...]] = None,
             standard: str = "auto", depth: str = "quick", semantic_when_capped: Optional[bool] = None) -> Report:
    pdf = Path(pdf)
    cat = catalog or default_catalog()
    cfg: ScoringConfig = load_scoring(scoring_path)
    facts = extract(pdf)
    std = standard_for(facts.pdf_version, standard)
    if verapdf_profiles is None:
        verapdf_profiles = STANDARD_PROFILES[std]
    if scoring_profiles is None:
        scoring_profiles = (std,)
    renderer = Renderer(pdf)
    vres: dict[str, Any] = {}
    if use_verapdf:
        for prof in verapdf_profiles:
            vres[prof] = vp.run_profile(pdf, prof)
    mapping = load_verapdf_mapping()
    mapped = vp.map_results(vres, mapping) if vres else {"by_requirement": {}, "unmapped": [], "not_in_mapping": []}
    ctx = checks_base.CheckContext(facts=facts, thresholds=cfg.thresholds, sampling=cfg.sampling,
                                   verapdf={"results": vres, "mapped": mapped, "scoring_profiles": scoring_profiles} if vres else None,
                                   renderer=renderer, standard=std)
    # --- GenAI provider ----------------------------------------------------
    reason = None
    try:
        prov = build_provider(provider, model)
    except ProviderUnavailable as exc:
        prov, reason = None, f"Modell nicht verfügbar: {exc}"
    if reason is not None:
        pass
    elif prov is None:
        reason = "kein Modell konfiguriert (--provider/--model bzw. PDFEVAL_PROVIDER)"
    else:
        ok, why = prov.available()
        if not ok:
            reason, prov = f"Modell nicht verfügbar: {why}", None
        elif not prov.local and not (allow_external or os.environ.get("PDFEVAL_ALLOW_EXTERNAL", "").lower() in ("1", "true", "yes")):
            reason, prov = "externer Provider ohne Freigabe (--allow-external bzw. PDFEVAL_ALLOW_EXTERNAL=true)", None
    if prov is not None and cfg.semantic.get("reasoning_effort") and isinstance(getattr(prov, "opts", None), dict):
        prov.opts.setdefault("reasoning_effort", cfg.semantic["reasoning_effort"])
    if depth not in SEMANTIC_DEPTHS:
        raise ValueError(f"unbekannte Tiefe {depth!r} (erlaubt: {', '.join(SEMANTIC_DEPTHS)})")
    sem_cfg = {**cfg.semantic, **SEMANTIC_DEPTHS[depth]}
    if depth == "quick" and cfg.sampling.get("max_items_quick"):
        sem_cfg["max_items_cap"] = int(cfg.sampling["max_items_quick"])
    engine = SemanticEngine(prov, {**sem_cfg, "pass_threshold": cfg.semantic_pass_threshold,
                                   "max_items_default": cfg.sampling["max_items_default"]},
                            cache_dir or Path(os.environ.get("PDFEVAL_CACHE_DIR", ".pdfeval-cache")) / "semantic",
                            cfg.sampling["seed"], generator_model, reason)
    # --- phase 1: deterministic rules (all requirements) ----------------------------------------------------
    d_results: dict[str, RuleResult] = {}
    cat_rule = {x.rule_id: x for x in cat.rules}
    for req in cat.requirements:
        for rule in cat.rules_for(req.id):
            if rule.test_type != "D":
                continue
            fn = checks_base.REGISTRY.get(rule.assessment_logic.implementation)
            if fn is None:
                d_results[rule.rule_id] = _rule_result(rule, [], error=f"Implementierung {rule.assessment_logic.implementation} fehlt")
                continue
            try:
                d_results[rule.rule_id] = _rule_result(rule, fn(ctx, rule))
            except Exception as exc:  # Werkzeugfehler -> inconclusive, nie pass
                log.exception("rule %s failed", rule.rule_id)
                d_results[rule.rule_id] = _rule_result(rule, [], error=f"{type(exc).__name__}: {exc}")
    # --- integrity (before GenAI: it can cap Q) ---------------------------------------------------------------
    if original is not None:
        integ = check_integrity(extract(original), facts, cfg.integrity)
        integ["original"] = Path(original).name
    else:
        integ = {"performed": False, "status": "not_performed", "reason": "kein Original übergeben"}
    # --- phase 2: does S still matter for Q? ------------------------------------------------------------------
    skip_reason = None
    if prov is not None and not (semantic_when_capped if semantic_when_capped is not None
                                 else not cfg.semantic.get("skip_when_q_capped", True)):
        skip_reason = _q_fixed_without_s(cat, cfg, d_results, integ["status"] == "integrity_failed")
    # --- phase 3: semantic rules, results in catalogue order --------------------------------------------------
    req_results: list[RequirementResult] = []
    rows = []
    manual: list[dict[str, Any]] = []
    pre: dict[str, Any] = {}
    if not skip_reason and engine.provider is not None:
        # model calls of all S rules in parallel (inputs built in this thread, results used in catalogue order below)
        s_rules = [r for q in cat.requirements for r in cat.rules_for(q.id) if r.test_type != "D"]
        pre = engine.evaluate_many(s_rules, ctx, ai_concurrency())
    for req in cat.requirements:
        rr: list[RuleResult] = []
        for rule in cat.rules_for(req.id):
            if rule.test_type == "D":
                rr.append(d_results[rule.rule_id])
                continue
            from pdfeval.semantic.engine import SemanticOutcome
            if skip_reason:
                out = SemanticOutcome("inconclusive", None, [], 0, 0, reason=skip_reason)
            else:
                try:
                    out = pre.get(rule.rule_id) if rule.rule_id in pre else engine.evaluate(rule, ctx)
                    if isinstance(out, BaseException):
                        raise out
                except ProviderUnavailable as exc:
                    engine.provider = None
                    engine.unavailable_reason = f"Modell während des Laufs nicht verfügbar: {exc}"
                    out = engine.evaluate(rule, ctx)
                except Exception as exc:
                    log.exception("semantic rule %s failed", rule.rule_id)
                    out = SemanticOutcome("inconclusive", None, [], 0, 0, reason=f"{type(exc).__name__}: {exc}")
            rr.append(_semantic_result(rule, out))
        for r in rr:
            r.evidence_class = evidence_class(r)
        by_id = {r.rule_id: r for r in rr}
        for r in rr:  # ADR-0026: offene Kandidaten einer D-Regel, die die zuständige S-Regel konklusiv beurteilt hat
            target = by_id.get(getattr(cat_rule.get(r.rule_id), "resolved_by", None) or "")
            if r.status == "inconclusive" and target is not None and target.status in ("pass", "fail"):
                r.resolved_by = target.rule_id
        rule_rows = [{"test_type": r.test_type, "status": r.status, "score": r.score,
                      "critical": bool(r.semantic and r.semantic.critical_items)} for r in rr if not r.resolved_by]
        agg = requirement_aggregate(req, rule_rows)
        hints = sorted({f.hint for r in rr for f in r.findings if f.hint and f.status == "fail"})
        for r in rr:
            if r.status == "inconclusive" and not r.resolved_by:
                manual.append({"requirement_id": req.id, "rule_id": r.rule_id, "reason": (r.error or (r.semantic.reason if r.semantic else None)
                               or "; ".join(sorted({f.message for f in r.findings if f.status == "inconclusive"}))[:300])})
        req_results.append(RequirementResult(
            id=req.id, title=req.title, title_de=req.title_de, principle=req.principle, guideline=req.guideline, tier=req.tier,
            type=req.type, blocker=req.blocker, report_only=req.report_only, references=req.references.model_dump(),
            discrepancies=req.discrepancies, applicable=agg["applicable"], tested=agg["tested"], status=agg["status"],
            t_score=agg["t_score"], s_score=agg["s_score"], rules=rr, action_hints=hints))
        rows.append({"id": req.id, "tier": req.tier, "blocker": req.blocker, "report_only": req.report_only, **agg,
                     "rules": rule_rows})
    scores = compute(rows, cfg, integrity_failed=integ["status"] == "integrity_failed", s_skipped=bool(skip_reason))
    for q in req_results:  # ADR-0014: Urteil je Anforderung (met / minor / not_met)
        q.assessment = scores["assessments"].get(q.id)
    scores.pop("assessments", None)
    scores["S_basis"] = _s_basis(req_results)
    det = json.dumps([{"id": r.id, "rules": [{"id": x.rule_id, "status": x.status, "score": x.score, "instances": x.instances,
                                              "findings": [f.model_dump() for f in x.findings]} for x in r.rules if x.test_type == "D"]}
                      for r in req_results] + [scores["T"], integ.get("status")], sort_keys=True, ensure_ascii=False)
    validator = {"available": vp.discover().get("available"), "version": vp.discover().get("version"),
                 "profiles": {k: {kk: vv for kk, vv in v.items() if kk != "rules"} | {"rules_total": len(v.get("rules", []))}
                              for k, v in vres.items()},
                 "standard": std, "standard_name": STANDARD_NAMES[std],
                 "scoring_profiles": list(scoring_profiles), "mapping_version": mapping.get("mapping_version"),
                 "unmapped": mapped["unmapped"], "not_in_mapping": mapped["not_in_mapping"],
                 "failed_rules": sorted({(r["profile"], r["key"], r["description"][:140], rid) for rid, lst in mapped["by_requirement"].items()
                                         for r in lst if r["failed"]}),
                 "note": "Jede ausgeführte Validator-Regel ist über catalog/verapdf_mapping.yaml einer Anforderung zugeordnet "
                         "oder unter 'unmapped' (mit Begründung) bzw. 'not_in_mapping' aufgeführt."}
    sem_meta = {"enabled": engine.provider is not None or any(r.status in ("pass", "fail") for q in req_results for r in q.rules if r.test_type == "S"),
                "provider": prov.describe() if prov else None, "unavailable_reason": reason if prov is None else None,
                "template_version": TEMPLATE_VERSION, "depth": depth, "repeats": sem_cfg["repeats"], "max_score_range": cfg.semantic["max_score_range"],
                "repeat_policy": sem_cfg.get("repeat_policy", "fixed") if sem_cfg["repeats"] > 1 else "single",
                "max_items_cap": sem_cfg.get("max_items_cap"), "prefilter": bool(sem_cfg.get("prefilter", True)),
                "skipped": skip_reason,
                "generator_model": generator_model, "independence_warning": next((w for w in engine.warnings if "Unabhängigkeit" in w), None),
                "warnings": engine.warnings, "totals": engine.totals(), "calls": engine.ledger,
                "status": "real_model" if prov else "untested_no_model"}
    headline = "integrity_failed" if integ["status"] == "integrity_failed" else scores["conformance_status"]
    rep = Report(
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        input={"file": pdf.name, "sha256": facts.sha256, "pages": facts.n_pages, "pdf_version": facts.pdf_version,
               "standard": std,
               "tagged": facts.has_struct_tree and bool(facts.marked), "encrypted": facts.encrypted, "title": facts.xmp_title or facts.info_title,
               "lang": facts.lang, "extraction_errors": facts.errors[:20]},
        scores={k: v for k, v in scores.items() if k != "conformance_status"}, conformance_status=scores["conformance_status"],
        conformance_disclaimer=DISCLAIMER, headline_status=headline, integrity=integ, requirements=req_results,
        validator=validator, semantic=sem_meta, evidence_summary=evidence_summary(req_results),
        methodology={"catalog_version": cat.catalog_version, "catalog_digest": cat.digest, "rules": len(cat.rules),
                     "scoring_config_version": cfg.config_version, "scoring_config_digest": cfg.digest(),
                     "scoring_config": cfg.model_dump(), "sampling": cfg.sampling, "versions": _versions(),
                     "process": ["Core/Supplemental-Anforderungen (43)", "Evaluationskriterien je Regel (Applicability, Test Input, "
                                 "Expected Outcome, Assessment Logic)", "quantitative (D) und qualitative (S) Tests",
                                 "deterministisch: pass/fail/N/A/inconclusive", "GenAI: Rubrik 0–4, Median aus Läufen",
                                 "Zusammenführung zu T, S, Q", "Bericht mit Technical, Semantic und Quality Score"]},
        limitations=LIMITATIONS + ([QUICK_LIMITATION] if depth == "quick" and prov is not None else [])
        + ([DEEP_LIMITATION] if depth == "deep" and prov is not None else [])
        + ([f"GenAI-Bewertung übersprungen: {skip_reason}"] if skip_reason else []) + (["GenAI-Evaluation lief nicht (kein Modell): S und Q sind nicht berechnet; semantische Regeln "
                                    "sind 'inconclusive'."] if prov is None else []),
        manual_review=manual, deterministic_digest=hashlib.sha256(det.encode()).hexdigest(),
        navigation=_navigation(facts, ctx))
    return rep


def ai_concurrency() -> int:
    """Parallele Modellaufrufe je Dokument (PDFEVAL_AI_CONCURRENCY, Standard 3; uniGPT erlaubt 4 je Schlüssel, eine
    bleibt für pdfa11y frei). 1 = nacheinander wie bis Version 1.11 des Katalogs."""
    try:
        return max(1, int(os.environ.get("PDFEVAL_AI_CONCURRENCY", "3")))
    except ValueError:
        return 3


def _q_fixed_without_s(cat, cfg: ScoringConfig, d_results: dict[str, RuleResult], integrity_failed: bool) -> Optional[str]:
    """Reason to skip GenAI when Q is already determined: a cap applies (blocker D-fail or integrity_failed) and
    alpha*T alone reaches it, so Q = cap for every possible S in [0, 1]."""
    blocker = [r for r in cfg.blocker_requirements
               if any(d_results[x.rule_id].status == "fail" for x in cat.rules_for(r) if x.test_type == "D")]
    caps = ([cfg.blocker_cap] if blocker else []) + ([cfg.integrity_cap] if integrity_failed else [])
    if not caps:
        return None
    rows = []
    for req in cat.requirements:
        dr = [d_results[x.rule_id] for x in cat.rules_for(req.id) if x.test_type == "D"]
        agg = requirement_aggregate(req, [{"test_type": "D", "status": r.status, "score": r.score} for r in dr])
        rows.append((cfg.weights[req.tier], agg["t_score"]))
    from pdfeval.scoring import weighted
    T = weighted(rows)
    cap = min(caps)
    if T is None or cfg.alpha * T < cap:
        return None
    why = (f"Blocker-Fail {blocker}" if blocker else "") + (" und " if blocker and integrity_failed else "") + \
          ("integrity_failed" if integrity_failed else "")
    return (f"{why}: Q ist auf {cap:.2f} begrenzt und α·T = {cfg.alpha * T:.3f} ≥ {cap:.2f}, also Q = {cap:.2f} für jedes S; "
            "GenAI-Bewertung übersprungen (erzwingen mit --semantic-when-capped)")


def _s_basis(req_results: list[RequirementResult]) -> dict[str, Any]:
    """What S rests on: rules and items scored, by method, and how many were at the pass/fail boundary."""
    items = [i for r in req_results for x in r.rules if x.test_type == "S" and x.semantic for i in x.semantic.items]
    scored = [i for i in items if i.status == "scored"]
    return {"rules_scored": sum(1 for r in req_results for x in r.rules if x.test_type == "S" and x.score is not None),
            "items_scored": len(scored), "items_inconclusive": len(items) - len(scored),
            "items_genai": sum(1 for i in scored if i.method == "genai"),
            "items_deterministic": sum(1 for i in scored if i.method == "deterministic"),
            "items_borderline": sum(1 for i in scored if i.borderline),
            "items_repeated": sum(1 for i in scored if i.runs > 1)}


def _navigation(facts, ctx) -> dict[str, Any]:
    from pdfeval.navigation import navigation_profile
    try:
        return navigation_profile(facts, ctx.role)
    except Exception as exc:  # Messfehler dürfen die Evaluation nicht abbrechen – sichtbar melden
        log.exception("navigation profile failed")
        return {"informative": True, "error": f"{type(exc).__name__}: {exc}"}


def report_rows(rep_json: dict) -> list[dict]:
    """Rebuild scoring rows from a stored report (for sensitivity analysis)."""
    rows = []
    for r in rep_json["requirements"]:
        rows.append({"id": r["id"], "tier": r["tier"], "blocker": r["blocker"], "report_only": r["report_only"], "status": r["status"],
                     "t_score": r["t_score"], "s_score": r["s_score"], "applicable": r["applicable"], "tested": r["tested"],
                     "technical_tested": all(x["status"] in ("pass", "fail") for x in r["rules"] if x["test_type"] == "D" and x["status"] != "not_applicable"),
                     "semantic_tested": all(x["status"] in ("pass", "fail") for x in r["rules"] if x["test_type"] == "S" and x["status"] != "not_applicable"),
                     "rules": [{"test_type": x["test_type"], "status": x["status"], "score": x["score"],
                                "critical": bool((x.get("semantic") or {}).get("critical_items"))}
                               for x in r["rules"] if not x.get("resolved_by")]})
    return rows
