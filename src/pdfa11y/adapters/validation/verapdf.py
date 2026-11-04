"""veraPDF integration (external process).

* discovers the installed binary, version and profiles (``verapdf --list``);
* chooses an explicit profile: ``ua1`` (ISO 14289-1) for PDF 1.x, ``ua2``
  (ISO 14289-2) for PDF 2.0, or ``wt1a`` (WTPDF 1.0 Accessibility) on request;
* preserves the raw JSON report and maps failed rules to requirement IDs.

If veraPDF is not installed or crashes, results are reported as ``not_run``
- never as passed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from pdfa11y.adapters.validation.checks import CheckResult, CheckStatus

# ISO 14289-1 clause -> requirement IDs of the catalogue (config/requirements.yaml)
UA1_CLAUSE_MAP: list[tuple[str, list[str]]] = [
    ("5", ["ROB-05"]),  # PDF/UA identification
    ("6.2", ["ROB-05"]),
    ("7.1", ["PER-03", "PER-06", "ROB-01", "ROB-02", "OPE-04"]),
    ("7.2", ["UND-01", "PER-19"]),
    ("7.3", ["PER-01", "PER-02"]),
    ("7.4", ["PER-08", "OPE-06"]),
    ("7.5", ["PER-13"]),
    ("7.6", ["PER-11"]),
    ("7.7", ["PER-20"]),
    ("7.9", ["PER-06"]),
    ("7.10", ["ROB-02"]),
    ("7.11", ["ROB-02"]),
    ("7.15", ["ROB-02"]),
    ("7.16", ["ROB-06"]),
    ("7.18", ["OPE-07", "OPE-05"]),
    ("7.20", ["ROB-02"]),
    ("7.21", ["PER-19", "ROB-04"]),
]
UA2_CLAUSE_MAP: list[tuple[str, list[str]]] = [
    ("5", ["ROB-05"]), ("8.2", ["PER-06", "ROB-01", "ROB-02"]), ("8.4", ["PER-19", "ROB-04"]),
    ("8.5", ["PER-06"]), ("8.9", ["OPE-07"]), ("8.11", ["PER-03"]), ("8.2.5", ["PER-08", "PER-13", "PER-11"]),
]


@dataclass
class VeraPDFInfo:
    available: bool
    binary: Optional[str] = None
    version: Optional[str] = None
    profiles: dict[str, str] = field(default_factory=dict)
    error: Optional[str] = None


@lru_cache(maxsize=4)
def discover(binary: str = "verapdf") -> VeraPDFInfo:
    path = shutil.which(binary)
    if not path:
        return VeraPDFInfo(available=False, error=f"'{binary}' not found on PATH")
    try:
        v = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60)
        m = re.search(r"veraPDF\s+([\d.]+)", v.stdout + v.stderr)
        lst = subprocess.run([path, "--list"], capture_output=True, text=True, timeout=60)
        profiles = {}
        for line in lst.stdout.splitlines():
            mm = re.match(r"\s+(\w+)\s+-\s+(.*)$", line)
            if mm:
                profiles[mm.group(1)] = mm.group(2).strip()
        return VeraPDFInfo(available=True, binary=path, version=m.group(1) if m else None, profiles=profiles)
    except (OSError, subprocess.SubprocessError) as exc:
        return VeraPDFInfo(available=False, binary=path, error=str(exc))


def choose_profile(requested: str, pdf_version: str, info: VeraPDFInfo) -> tuple[Optional[str], str]:
    """Return (profile flavour, reason)."""
    if requested != "auto":
        if requested not in info.profiles:
            return None, f"requested profile '{requested}' not supported by installed veraPDF ({sorted(info.profiles)})"
        return requested, "explicitly requested"
    if pdf_version.startswith("2"):
        if "ua2" in info.profiles:
            return "ua2", "PDF 2.0 document -> ISO 14289-2 (PDF/UA-2)"
        return None, "PDF 2.0 document but veraPDF lacks a ua2 profile"
    if "ua1" in info.profiles:
        return "ua1", f"PDF {pdf_version} document -> ISO 14289-1 (PDF/UA-1)"
    return None, "installed veraPDF lacks a ua1 profile"


@dataclass
class VeraPDFRun:
    ran: bool
    profile: Optional[str]
    profile_reason: str
    compliant: Optional[bool] = None
    passed_rules: int = 0
    failed_rules: int = 0
    failed_checks: int = 0
    failures: list[dict[str, Any]] = field(default_factory=list)
    raw: Optional[dict] = None
    error: Optional[str] = None
    version: Optional[str] = None
    duration_s: float = 0.0
    clauses: dict[str, dict[str, int]] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        return {"ran": self.ran, "profile": self.profile, "profile_reason": self.profile_reason,
                "compliant": self.compliant, "passed_rules": self.passed_rules, "failed_rules": self.failed_rules,
                "failed_checks": self.failed_checks, "error": self.error, "version": self.version,
                "clauses": self.clauses,
                "failures": [{k: v for k, v in f.items() if k != "checks"} for f in self.failures]}


def run_verapdf(pdf: Path, profile: str = "auto", pdf_version: str = "1.7", binary: str = "verapdf",
                timeout_s: int = 600, max_failures_displayed: int = 20) -> VeraPDFRun:
    import time
    info = discover(binary)
    if not info.available:
        return VeraPDFRun(ran=False, profile=None, profile_reason="", error=info.error)
    flavour, reason = choose_profile(profile, pdf_version, info)
    if flavour is None:
        return VeraPDFRun(ran=False, profile=None, profile_reason=reason, error=reason, version=info.version)
    t0 = time.monotonic()
    try:
        p = subprocess.run([info.binary, "--format", "json", "-f", flavour, "--success", "--maxfailuresdisplayed",
                            str(max_failures_displayed), str(pdf)], capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return VeraPDFRun(ran=False, profile=flavour, profile_reason=reason, error=f"timeout after {timeout_s}s",
                          version=info.version)
    dt = time.monotonic() - t0
    try:
        data = json.loads(p.stdout)
        job = data["report"]["jobs"][0]
        vr = job.get("validationResult")
        if isinstance(vr, list):
            vr = vr[0] if vr else None
        if vr is None:
            raise KeyError("validationResult missing: " + json.dumps(job.get("itemDetails", {}))[:300])
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        return VeraPDFRun(ran=False, profile=flavour, profile_reason=reason, version=info.version, duration_s=dt,
                          error=f"could not parse veraPDF output (exit {p.returncode}): {exc}; stderr={p.stderr[-400:]}")
    d = vr["details"]
    failures = [rs for rs in d.get("ruleSummaries", []) if rs.get("ruleStatus") == "FAILED"]
    clauses: dict[str, dict[str, int]] = {}
    for rs in d.get("ruleSummaries", []):
        if rs.get("ruleStatus") == "PASSED":
            rs["checks"] = []  # keep counts, drop per-object detail of passed checks (size)
        c = _clause_group(str(rs.get("clause")))
        agg = clauses.setdefault(c, {"rules": 0, "passed_checks": 0, "failed_checks": 0, "failed_rules": 0})
        agg["rules"] += 1
        agg["passed_checks"] += int(rs.get("passedChecks") or 0)
        agg["failed_checks"] += int(rs.get("failedChecks") or 0)
        agg["failed_rules"] += rs.get("ruleStatus") == "FAILED"
    return VeraPDFRun(clauses=clauses, ran=True, profile=flavour, profile_reason=reason, compliant=bool(vr.get("compliant")),
                      passed_rules=d.get("passedRules", 0), failed_rules=d.get("failedRules", 0),
                      failed_checks=d.get("failedChecks", 0), failures=failures, raw=data, version=info.version,
                      duration_s=round(dt, 3))


def _clause_group(clause: str) -> str:
    parts = clause.split(".")
    return ".".join(parts[:2]) if len(parts) >= 2 else parts[0]


def requirement_ids_for(clause: str, profile: str) -> list[str]:
    table = UA2_CLAUSE_MAP if profile == "ua2" else UA1_CLAUSE_MAP
    best: list[str] = []
    best_len = -1
    for prefix, reqs in table:
        if (clause == prefix or clause.startswith(prefix + ".")) and len(prefix) > best_len:
            best, best_len = reqs, len(prefix)
    return best or ["ROB-02"]


def to_checks(run: VeraPDFRun) -> list[CheckResult]:
    method = f"verapdf:{run.profile or 'none'}"
    if not run.ran:
        return [CheckResult(check_id="V00", title="veraPDF validation", requirement_ids=["ROB-05"], method=method,
                            status=CheckStatus.NOT_RUN, failure_kind="validator_unavailable",
                            evidence=[run.error or "not run"], confidence=0.0)]
    out = [CheckResult(check_id="V00", title=f"veraPDF {run.profile} overall", requirement_ids=["ROB-05"], method=method,
                       status=CheckStatus.PASS if run.compliant else CheckStatus.FAIL,
                       measured={"passed_rules": run.passed_rules, "failed_rules": run.failed_rules,
                                 "failed_checks": run.failed_checks, "version": run.version},
                       evidence=[run.profile_reason])]
    for clause, agg in sorted(run.clauses.items()):
        reqs = requirement_ids_for(clause, run.profile or "ua1")
        if agg["failed_rules"]:
            continue  # represented by the per-rule failures below
        applicable = agg["passed_checks"] > 0
        out.append(CheckResult(
            check_id=f"V-{clause}", title=f"veraPDF clause {clause}: {agg['rules']} rules, no failures",
            requirement_ids=reqs, method=method,
            status=CheckStatus.PASS if applicable else CheckStatus.NOT_APPLICABLE, applicable=applicable,
            measured=agg, evidence=["no objects of this clause were present"] if not applicable else []))
    for f in run.failures:
        clause = str(f.get("clause"))
        out.append(CheckResult(
            check_id=f"V-{clause}-{f.get('testNumber')}", title=f.get("description", "")[:200],
            requirement_ids=requirement_ids_for(clause, run.profile or "ua1"), method=method, status=CheckStatus.FAIL,
            measured={"failed_checks": f.get("failedChecks"), "object": f.get("object"), "test": f.get("test")},
            evidence=[c.get("context", "")[:300] for c in (f.get("checks") or [])[:3]],
            failure_kind="invalid_implementation"))
    return out
