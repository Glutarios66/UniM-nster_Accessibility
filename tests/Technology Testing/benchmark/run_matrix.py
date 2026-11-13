"""Serieller, fortsetzbarer Benchmark-Runner. Ein Lauf = eine Konfiguration auf einem Dokument (ggf. Wiederholung r).

uv run python run_matrix.py PHASE [--only REGEX] [--docs REGEX] [--dry]
Ergebnisse: var/bench/runs/<config>/<doc>[_rN]/  Index: results/runs.jsonl
"""
from __future__ import annotations

import argparse, glob, json, os, re, subprocess, sys, time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
RUNS = ROOT / "var" / "bench" / "runs"
INDEX = HERE / "results" / "runs.jsonl"
CORPUS = yaml.safe_load((HERE / "corpus.yaml").read_text(encoding="utf-8"))
TOTAL_CAP, PER_RUN = 2.39, 0.30  # 2.0 -> 2.3 (author, 2026-11-12); 2026-11-13: the author approved about 0.35-0.4 more
# credits for the cue-first re-run of regress_tables; tt_on (0.407) was moved to superseded, so the cap is the remaining
# counted spend 1.89 + 0.5 (approved amount plus margin)
LOCAL = HERE / "pipelines"

# id -> (pipeline, uses AI, comparison group)
CONFIGS = {
    "b_baseline": ("baseline", False), "s_opendataloader": ("opendataloader", False), "s_docling": ("docling", False),
    "s_doclayout_yolo": ("doclayout_yolo", False), "s_paddle_layout": ("paddle_layout", False),
    "w_odl_tagged": ("opendataloader_tagged", False), "f_local": ("formulas", False),
    "g_llm": (str(LOCAL / "g_llm.yaml"), True), "g_alt": (str(LOCAL / "g_alt.yaml"), True),
    "g_formula": (str(LOCAL / "g_formula.yaml"), True), "g_vlm": ("image_first", True), "g_full": ("hybrid", True),
    "p_det": (str(LOCAL / "p_det.yaml"), False), "p_ai": ("preserve", True), "p_fix": ("fix_metadata", False),
    "a_auto": ("auto", True),
    # Endkonfiguration (Stand nach der Dev-Auswertung, danach eingefroren)
    "fb_baseline": ("baseline", False), "fh_hybrid": ("hybrid", True), "fp_preserve": ("preserve", True), "fa_auto": ("auto", True),
    "fa_auto_noai": ("auto", False), "fh_nollm": (str(LOCAL / "fh_nollm.yaml"), True),
    "o_tess_eng": (str(LOCAL / "o_tess_eng.yaml"), False), "o_tess_deu": (str(LOCAL / "o_tess_deu.yaml"), False),
    "o_easy": (str(LOCAL / "o_easy.yaml"), False), "o_paddle": (str(LOCAL / "o_paddle.yaml"), False),
    # Bildbasierte Strukturanalyse (image_first) mit verschiedenen VLM-Anbietern (Nachtrag 2026-11-08)
    "v_gemma": ("image_first", True), "v_openai": ("image_first", True), "v_anthropic": ("image_first", True),
    "v_gemini": ("image_first", True),
    # Regressionsprüfung 2026-11-11: dieselbe Codebasis mit (on) und ohne (off) TOC aus verlinkten Einträgen,
    # Slug-Bindestrich-URLs und VLM-bestätigte Vektor-Logos
    "xb_off": (str(LOCAL / "x_base_off.yaml"), False), "xb_on": ("baseline", False),
    "xh_off": (str(LOCAL / "x_hyb_off.yaml"), True), "xh_on": ("hybrid", True),
    # Regressionsprüfung 2026-11-12 (D31): hybrid mit (on) und ohne (off) LLM-Tabellenstruktur genai_tables
    "tt_off": (str(LOCAL / "x_tab_off.yaml"), True), "tt_on": ("hybrid", True),
}
# Umgebungsvariablen je Konfiguration (überschreiben .env). Freigabe für OpenAI, Anthropic und Gemini: Auftrag des
# Autors vom 2026-11-08, nur für die Test Files.
ENV = {
    "v_gemma": {"PDFA11Y_VLM_PROVIDER": "unigpt", "PDFA11Y_VLM_MODEL": "gemma-4-31B-it"},
    "v_openai": {"PDFA11Y_VLM_PROVIDER": "openai", "PDFA11Y_VLM_MODEL": "gpt-5.5"},
    "v_anthropic": {"PDFA11Y_VLM_PROVIDER": "anthropic", "PDFA11Y_VLM_MODEL": "claude-opus-5-5"},
    "v_gemini": {"PDFA11Y_VLM_PROVIDER": "gemini", "PDFA11Y_VLM_MODEL": "gemini-3.5-flash", "PDFA11Y_AI_MAX_RETRIES": "6"},
}
USD_CAP_PER_RUN = 3.0
DIGITAL = lambda d: d["type"] not in ("scan_clean", "scan_noisy")
SCAN = lambda d: d["type"] in ("scan_clean", "scan_noisy")
PHASES = {  # phase -> [(configs, doc filter, repeats)]
    "dev": [(["b_baseline", "s_opendataloader", "s_docling", "s_doclayout_yolo", "s_paddle_layout", "w_odl_tagged", "f_local",
              "g_llm", "g_alt", "g_formula", "g_vlm", "p_det", "p_ai", "p_fix", "a_auto"],
             lambda d: d["split"] == "dev" and DIGITAL(d), 1),
            (["g_full"], lambda d: d["split"] == "dev" and DIGITAL(d), 1),
            (["o_tess_eng", "o_tess_deu", "o_easy", "o_paddle", "g_full"], lambda d: d["split"] == "dev" and SCAN(d), 1)],
    "final": [(["fb_baseline", "fh_hybrid", "fp_preserve", "fa_auto"], lambda d: d["split"] in ("dev", "holdout", "control"), 1),
              (["fh_nollm"], lambda d: d["split"] == "holdout" and DIGITAL(d) and d["type"] != "pdf20", 1)],
    "ext": [(["fb_baseline", "fp_preserve", "fa_auto_noai"], lambda d: d["split"] == "extended", 1)],
    "regress": [(["xb_off", "xb_on", "xh_off", "xh_on"],
                 lambda d: d["split"] in ("dev", "holdout") and DIGITAL(d) and d["type"] != "pdf20", 1)],
    "regress_tables": [(["tt_off", "tt_on"],
                        lambda d: d["split"] in ("dev", "holdout") and DIGITAL(d) and d["type"] != "pdf20", 1)],
    "vision": [(["v_gemma", "v_openai", "v_anthropic", "v_gemini"],
                lambda d: d["split"] in ("dev", "holdout") and DIGITAL(d) and d["type"] != "pdf20", 1)],
}


def doc_path(d: dict) -> Path:
    if d.get("derived"):
        return ROOT / "var" / "bench" / "corpus" / f"{d['id']}.pdf"
    return ROOT / CORPUS["root"] / d["file"]


def spent() -> float:
    s = 0.0
    for m in glob.glob(str(RUNS / "*" / "*" / "manifest.json")):
        try:
            a = json.load(open(m))["metrics"]["ai"]
            s += max(a.get("unigpt_credits") or 0, a.get("unigpt_reported_cost") or 0)
        except Exception:
            pass
    return s


def run_one(cfg: str, d: dict, rep: int, dry: bool) -> None:
    pipeline, ai = CONFIGS[cfg]
    name = d["id"] + (f"_r{rep}" if rep else "")
    out = RUNS / cfg / name
    if (out / "run.json").exists():
        return
    if dry:
        print("WOULD", cfg, name)
        return
    if ai and not d["ai"]:  # keine Freigabe für uniGPT
        if cfg != "fp_preserve":
            return
        ai = False
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PDFA11Y_AUTO_OUT="off", TESSDATA_PREFIX=str(ROOT / "var/models/tessdata"),
               PDFA11Y_ALLOW_EXTERNAL_AI="true" if ai else "false")
    left = min(PER_RUN, TOTAL_CAP - spent())
    if ai and left <= 0:
        print("BUDGET EXHAUSTED", cfg, name, flush=True)
        return
    env["PDFA11Y_MAX_CREDITS"] = f"{left:.6f}"
    if cfg in ENV:
        env.update(ENV[cfg], PDFA11Y_MAX_COST_USD=str(USD_CAP_PER_RUN), PDFA11Y_AI_TIMEOUT_S="300")
    cmd = ["/usr/bin/time", "-l", "uv", "run", "--quiet", "pdfa11y", "process", str(doc_path(d)), "-p", pipeline, "-o", str(out), "--no-cache"]
    t0 = time.time()
    try:
        with open(out / "pdfa11y.log", "w") as lg:
            rc = subprocess.run(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=lg, stderr=subprocess.STDOUT, timeout=3600).returncode
    except subprocess.TimeoutExpired:
        rc = 124
    log = (out / "pdfa11y.log").read_text(errors="replace")
    m = re.search(r"(\d+)\s+maximum resident set size", log)
    rec = {"config": cfg, "doc": d["id"], "rep": rep, "split": d["split"], "type": d["type"], "pipeline": pipeline, "rc": rc,
           "wall_s": round(time.time() - t0, 2), "peak_rss_mb": round(int(m.group(1)) / 2**20, 1) if m else None,
           "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (out / "run.json").write_text(json.dumps(rec))
    with open(INDEX, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(f"DONE {cfg:18s} {name:24s} rc={rc} {rec['wall_s']:7.1f}s  spent={spent():.4f}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("phase"); ap.add_argument("--only"); ap.add_argument("--docs"); ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    for cfgs, flt, reps in PHASES[a.phase]:
        for d in filter(flt, CORPUS["documents"]):
            if a.docs and not re.search(a.docs, d["id"]):
                continue
            for c in cfgs:
                if a.only and not re.search(a.only, c):
                    continue
                for r in range(reps):
                    run_one(c, d, r, a.dry)
    print("ALLDONE", flush=True)
