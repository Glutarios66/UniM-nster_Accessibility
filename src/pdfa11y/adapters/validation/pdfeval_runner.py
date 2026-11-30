from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

PDFEVAL_DIR = Path(__file__).resolve().parents[4] / "pdfeval"
# variables that would let pdfeval choose a GenAI provider or send content out
STRIP_ENV = ("PDFEVAL_PROVIDER", "PDFEVAL_MODEL", "PDFEVAL_ALLOW_EXTERNAL", "PDFEVAL_LITELLM_KEY",
             "PDFEVAL_LITELLM_URL", "PDFEVAL_REASONING_EFFORT", "PDFEVAL_MAX_CREDITS")


def command() -> Optional[list[str]]:
    env = os.environ.get("PDFA11Y_PDFEVAL_CMD", "").strip()
    if env:
        return shlex.split(env)
    exe = PDFEVAL_DIR / ".venv" / "bin" / "pdfeval"
    return [str(exe)] if exe.exists() else None


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    """The figures a run shows from a pdfeval report (scale and names as in pdfeval)."""
    sc = report.get("scores") or {}
    reqs = report.get("requirements") or []
    integrity = report.get("integrity")
    validator = report.get("validator") or {}
    counts: dict[str, int] = {}
    for r in reqs:
        counts[r.get("status") or "unknown"] = counts.get(r.get("status") or "unknown", 0) + 1
    return {
        "T": sc.get("T"), "S": sc.get("S"), "Q": sc.get("Q"), "q_status": sc.get("q_status"),
        "conformance_status": report.get("conformance_status"), "headline_status": report.get("headline_status"),
        "integrity": integrity.get("status") if isinstance(integrity, dict) else integrity,
        "requirements": counts, "failing": [r["id"] for r in reqs if r.get("status") == "fail"],
        "validator_failed_rules": len(validator.get("failed_rules") or []),
        "semantic": "not run (deterministic part only, D40)",
        "report_schema_version": report.get("report_schema_version"),
    }


def run_pdfeval(pdf: Path, original: Optional[Path], out_dir: Path, timeout_s: int = 900) -> dict[str, Any]:
    cmd = command()
    if not cmd:
        return {"ran": False, "reason": f"pdfeval not installed ({PDFEVAL_DIR / '.venv'} missing; set PDFA11Y_PDFEVAL_CMD)"}
    out_dir.mkdir(parents=True, exist_ok=True)
    args = cmd + ["evaluate", str(pdf), "-o", str(out_dir)]
    if original is not None:
        args += ["--original", str(original)]
    env = {k: v for k, v in os.environ.items() if k not in STRIP_ENV}
    t0 = time.monotonic()
    try:
        r = subprocess.run(args, cwd=out_dir, env=env, capture_output=True, text=True, timeout=timeout_s,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"ran": False, "reason": f"timeout after {timeout_s} s", "duration_s": round(time.monotonic() - t0, 1)}
    except OSError as exc:
        return {"ran": False, "reason": f"{type(exc).__name__}: {exc}"}
    dur = round(time.monotonic() - t0, 1)
    js = out_dir / f"{pdf.stem}.report.json"
    if r.returncode != 0 or not js.exists():
        return {"ran": False, "reason": f"pdfeval exit {r.returncode}: {(r.stderr or r.stdout)[-400:]}", "duration_s": dur}
    try:
        report = json.loads(js.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"ran": False, "reason": f"unreadable report: {exc}", "duration_s": dur}
    out = {"ran": True, "duration_s": dur, "report": str(js), **summarize(report)}
    html = out_dir / f"{pdf.stem}.report.html"
    if html.exists():
        out["report_html"] = str(html)
    return out
