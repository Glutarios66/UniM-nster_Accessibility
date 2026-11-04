"""veraPDF als externer Standard-Validator (PDF/UA-2 + ISO 32005, WTPDF 1.0 Accessibility/Reuse)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from pdfeval.catalog import load_verapdf_mapping
from pdfeval.checks.base import CheckContext, Finding, check

PROFILE_FLAVOURS = {"ua2": "PDF/UA-2 + Tagged PDF (ISO 14289-2, ISO/TS 32005)",
                    "wt1a": "WTPDF 1.0 Accessibility", "wt1r": "WTPDF 1.0 Reuse", "ua1": "PDF/UA-1 (nur Vergleich)"}


@lru_cache(maxsize=4)
def discover(binary: str = "verapdf") -> dict[str, Any]:
    path = shutil.which(binary)
    if not path:
        return {"available": False, "error": f"'{binary}' nicht gefunden"}
    try:
        v = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60)
        lst = subprocess.run([path, "--list"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "error": str(exc)}
    m = re.search(r"veraPDF\s+([\d.]+)", v.stdout + v.stderr)
    profiles = {mm.group(1): mm.group(2).strip() for mm in re.finditer(r"^\s+(\w+)\s+-\s+(.*)$", lst.stdout, re.M)}
    return {"available": True, "binary": path, "version": m.group(1) if m else None, "profiles": profiles}


def run_profile(pdf: Path, flavour: str, binary: str = "verapdf", timeout_s: int = 900) -> dict[str, Any]:
    info = discover(binary)
    if not info["available"]:
        return {"ran": False, "error": info["error"], "profile": flavour}
    if flavour not in info["profiles"]:
        return {"ran": False, "error": f"Profil {flavour} von veraPDF {info['version']} nicht unterstützt", "profile": flavour}
    try:
        p = subprocess.run([info["binary"], "--format", "json", "-f", flavour, "--success", "--maxfailuresdisplayed", "10",
                            str(pdf)], capture_output=True, text=True, timeout=timeout_s)
        data = json.loads(p.stdout)
        vr = data["report"]["jobs"][0]["validationResult"]
        vr = vr[0] if isinstance(vr, list) else vr
        d = vr["details"]
    except subprocess.TimeoutExpired:
        return {"ran": False, "error": f"Timeout nach {timeout_s}s", "profile": flavour}
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        return {"ran": False, "error": f"veraPDF-Ausgabe nicht auswertbar: {exc}", "profile": flavour}
    rules = []
    for rs in d.get("ruleSummaries", []):
        rules.append({"specification": rs.get("specification"), "clause": str(rs.get("clause")), "test": int(rs.get("testNumber", 0)),
                      "status": rs.get("ruleStatus"), "passed": int(rs.get("passedChecks") or 0), "failed": int(rs.get("failedChecks") or 0),
                      "description": rs.get("description", ""),
                      "contexts": [c.get("context", "")[:240] for c in (rs.get("checks") or []) if c.get("status") == "failed"][:5]})
    rules.sort(key=lambda r: (r["specification"] or "", r["clause"], r["test"]))
    return {"ran": True, "profile": flavour, "profile_name": vr.get("profileName"), "compliant": bool(vr.get("compliant")),
            "version": info["version"], "passed_rules": d.get("passedRules"), "failed_rules": d.get("failedRules"),
            "failed_checks": d.get("failedChecks"), "rules": rules}


def norm_spec(spec: str | None) -> str:
    """'ISO 14289-2:2024' (JSON-Bericht) -> 'ISO_14289_2' (Profil-XML)."""
    s = re.sub(r"[\s\-./]+", "_", (spec or "").split(":")[0].strip())
    return re.sub(r"(?<=[A-Za-z])(?=\d)", "_", s)


def spec_key(spec: str, clause: str, test: int) -> str:
    return f"{norm_spec(spec)}|{clause}|{test}"


def map_results(results: dict[str, dict], mapping: Optional[dict] = None) -> dict[str, Any]:
    """Assign every executed validator rule to a requirement (or list it as unmapped)."""
    mapping = mapping or load_verapdf_mapping()
    table = mapping.get("rules", {})
    out: dict[str, Any] = {"mapping_version": mapping.get("mapping_version"), "by_requirement": {}, "unmapped": [],
                           "not_in_mapping": []}
    for prof, res in results.items():
        if not res.get("ran"):
            continue
        for r in res["rules"]:
            key = spec_key(r["specification"], r["clause"], r["test"])
            entry = table.get(key)
            rec = {"profile": prof, "key": key, **{k: r[k] for k in ("status", "passed", "failed", "description", "contexts")}}
            if entry is None:
                out["not_in_mapping"].append(rec)
            elif entry.get("requirement_id") is None:
                rec["reason"] = entry.get("basis")
                out["unmapped"].append(rec)
            else:
                rec["basis"] = entry.get("basis")
                out["by_requirement"].setdefault(entry["requirement_id"], []).append(rec)
    return out


@check("verapdf_mapped")
def verapdf_mapped(ctx: CheckContext, rule) -> list[Finding]:
    vp = ctx.verapdf
    if vp is None or not any(r.get("ran") for r in vp["results"].values()):
        err = "; ".join(f"{k}: {v.get('error')}" for k, v in (vp or {}).get("results", {}).items()) if vp else "nicht konfiguriert"
        return [Finding("inconclusive", f"veraPDF nicht ausgeführt ({err})", "validator:verapdf")]
    scoring_profiles = vp["scoring_profiles"]
    recs = [r for r in vp["mapped"]["by_requirement"].get(rule.requirement_id, []) if r["profile"] in scoring_profiles]
    out = []
    for r in recs:
        if r["passed"] + r["failed"] == 0:
            continue
        method = f"validator:verapdf {vp['results'][r['profile']].get('version')} {r['profile']}"
        if r["failed"]:
            out.append(Finding("fail", f"{r['key']}: {r['description'][:160]}", method, obj=r["key"],
                               evidence=f"{r['failed']} fehlgeschlagene Prüfungen; " + " | ".join(r["contexts"][:2])))
        else:
            out.append(Finding("pass", f"{r['key']}: {r['passed']} Prüfungen bestanden", method, obj=r["key"]))
    if not out:
        out.append(Finding("not_applicable", "Keine zugeordneten Validator-Regeln mit geprüften Objekten", "validator:verapdf"))
    return out
