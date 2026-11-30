from __future__ import annotations

import csv, itertools, json, random, statistics as st, subprocess, sys
from collections import Counter, defaultdict
from pathlib import Path

import final_eval as fe

RUNS, RES, ROOT = fe.RUNS, fe.RES, fe.ROOT
SEED = 20261107
CORE = None


def jl(p, d=None):
    return fe.jload(p, d)


def report_of(edir: Path) -> dict | None:
    e = jl(edir / "eval.json")
    if not e or not e.get("report"):
        return None
    return jl(edir / e["report"])


def row(cfg: str, doc: dict) -> dict | None:
    rd = RUNS / cfg / doc["id"]
    r = jl(rd / "run.json")
    if not r:
        return None
    out = {k: r.get(k) for k in ("config", "doc", "group", "status", "route", "route_rule", "rc", "wall_s", "run_duration_s",
                                 "peak_rss_mb", "worker_peak_rss_mb", "verapdf_compliant", "verapdf_failed_rules",
                                 "credits", "ai_calls", "output_tokens", "ai_latency_s", "output", "fingerprint")}
    out["stage_s"] = defaultdict(float)
    out["stage_calls"] = defaultdict(int)
    for s in r.get("stages") or []:
        out["stage_s"][s["adapter"]] += s.get("duration_s") or 0
        out["stage_calls"][s["adapter"]] += s.get("calls") or 0
    e = jl(rd / "eval" / "eval.json")
    rep = report_of(rd / "eval") if e else None
    if e:
        out.update({"dedup_of": e.get("dedup_of"), "eval_secs": e.get("secs"), "eval_credits": e.get("credits") or 0,
                    "eval_calls": e.get("calls")})
    if rep:
        add_report(out, rep)
    return out


def add_report(out: dict, rep: dict) -> None:
    global CORE
    sc = rep.get("scores") or {}
    out.update({"T": sc.get("T"), "S": sc.get("S"), "Q": sc.get("Q"), "conf": rep.get("conformance_status"),
                "conf_strict": sc.get("conformance_status_strict"), "blockers": sc.get("blocker_failures") or [],
                "integrity": (rep.get("integrity") or {}).get("status"),
                "items": ((rep.get("semantic") or {}).get("totals") or {}).get("items_genai"),
                "sem_status": (rep.get("semantic") or {}).get("status")})
    reqs = rep.get("requirements") or []
    if CORE is None and reqs:
        CORE = {q["id"]: q["tier"] for q in reqs}
    out["not_met"] = [q["id"] for q in reqs if q.get("assessment") == "not_met"]
    out["not_met_core"] = [q["id"] for q in reqs if q.get("assessment") == "not_met" and q["tier"] == "core"]
    out["req"] = {q["id"]: {"a": q.get("assessment"), "t": q.get("t_score"), "s": q.get("s_score"), "status": q.get("status")} for q in reqs}
    v = ((rep.get("validator") or {}).get("profiles") or {})
    prof = "ua2" if (rep.get("input") or {}).get("pdf_version", "1").startswith("2") else "ua1"
    out["vera_eval"] = (v.get(prof) or {}).get("compliant")


def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(st.mean(xs), 4) if xs else None


def median(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 4) if xs else None


def boot(d, n=10000):
    rng = random.Random(SEED)
    ms = sorted(st.mean(rng.choices(d, k=len(d))) for _ in range(n))
    return [round(ms[int(.025 * n)], 4), round(ms[int(.975 * n)], 4)]


def wilcoxon(diff):
    nz = [v for v in diff if abs(v) > 1e-9]
    if len(diff) < 10 or len(nz) < 5:
        return None
    from scipy.stats import wilcoxon as w
    try:
        return round(float(w(nz, method="exact").pvalue), 4)
    except Exception:
        return round(float(w(nz).pvalue), 4)


def ref_score(r):
    x = r.get("ref") or {}
    a, b = x.get("role_macro_f1"), x.get("order")
    return (a + b) / 2 if a is not None and b is not None else None


def better(a: dict, b: dict, use_cost: bool = True) -> int:
    """+1 if a wins, -1 if b wins, 0 tie (PROTOCOL.md). Outputs with the same content fingerprint tie (their credits
    differ only by the run-to-run variation of the uniGPT cost figures)."""
    if a.get("fingerprint") and a.get("fingerprint") == b.get("fingerprint"):
        return 0
    ka = (bool(a.get("output")) and a.get("integrity") != "integrity_failed", bool(a.get("verapdf_compliant")))
    kb = (bool(b.get("output")) and b.get("integrity") != "integrity_failed", bool(b.get("verapdf_compliant")))
    if ka != kb:
        return 1 if ka > kb else -1
    fa, fb = a.get("verapdf_failed_rules") or 0, b.get("verapdf_failed_rules") or 0
    if fa != fb:
        return 1 if fa < fb else -1
    if a.get("Q") is not None and b.get("Q") is not None:
        if abs(a["Q"] - b["Q"]) >= 0.005:
            return 1 if a["Q"] > b["Q"] else -1
    elif a.get("T") is not None and b.get("T") is not None and abs(a["T"] - b["T"]) >= 0.005:
        return 1 if a["T"] > b["T"] else -1
    ra, rb = ref_score(a), ref_score(b)
    if ra is not None and rb is not None and abs(ra - rb) >= 0.01:
        return 1 if ra > rb else -1
    if use_cost and abs((a.get("credits") or 0) - (b.get("credits") or 0)) > 1e-9:
        return 1 if (a.get("credits") or 0) < (b.get("credits") or 0) else -1
    return 0


def wlt_q(rows_a, rows_b, tol=0.02):
    w = l = t = 0
    for d in rows_a:
        if d not in rows_b:
            continue
        qa, qb = rows_a[d].get("Q"), rows_b[d].get("Q")
        if qa is None or qb is None:
            continue
        if qa - qb > tol: w += 1
        elif qb - qa > tol: l += 1
        else: t += 1
    return [w, l, t]


def paired(rows_a, rows_b, metric="Q"):
    x = [(rows_a[d].get(metric), rows_b[d].get(metric)) for d in rows_a if d in rows_b]
    x = [(p, q) for p, q in x if p is not None and q is not None]
    if not x:
        return None
    diff = [p - q for p, q in x]
    return {"n": len(x), "mean_a": mean([p for p, _ in x]), "mean_b": mean([q for _, q in x]), "mean_diff": mean(diff),
            "median_diff": median(diff), "ci95": boot(diff) if len(x) > 1 else None, "wilcoxon_p": wilcoxon(diff),
            "wlt_tol002": wlt_q(rows_a, rows_b), "rule_wlt": rule_wlt(rows_a, rows_b)}


def rule_wlt(rows_a, rows_b):
    c = Counter(better(rows_a[d], rows_b[d]) for d in rows_a if d in rows_b)
    return [c[1], c[-1], c[0]]


def summarize(rows: dict) -> dict:
    v = [r for r in rows.values()]
    ok = [r for r in v if r.get("output")]
    return {"n": len(v), "outputs": len(ok), "status": dict(Counter(r.get("status") for r in v)),
            "verapdf_compliant": sum(bool(r.get("verapdf_compliant")) for r in ok),
            "verapdf_failed_rules_mean": mean([r.get("verapdf_failed_rules") or 0 for r in ok]),
            "integrity_passed": sum(r.get("integrity") == "passed" for r in ok),
            "integrity": dict(Counter(r.get("integrity") for r in ok)),
            "capped": sum(r.get("Q") == 0.4 for r in ok),
            "T": mean([r.get("T") for r in ok]), "S": mean([r.get("S") for r in ok]), "Q": mean([r.get("Q") for r in ok]),
            "Q_median": median([r.get("Q") for r in ok]),
            "Q_uncapped": mean([r.get("Q") for r in ok if r.get("Q") != 0.4]),
            "conf": dict(Counter(r.get("conf") for r in ok)),
            "not_met_core_docs": sum(bool(r.get("not_met_core")) for r in ok),
            "not_met_core_by_req": dict(Counter(x for r in ok for x in r.get("not_met_core") or []).most_common()),
            "not_met_supp_by_req": dict(Counter(x for r in ok for x in (r.get("not_met") or []) if x not in (r.get("not_met_core") or [])).most_common()),
            "wall_s_median": median([r.get("wall_s") for r in v]), "wall_s_mean": mean([r.get("wall_s") for r in v]),
            "wall_s_total": round(sum(r.get("wall_s") or 0 for r in v), 1),
            "peak_rss_mb_median": median([r.get("peak_rss_mb") for r in v]), "peak_rss_mb_max": max([r.get("peak_rss_mb") or 0 for r in v], default=None),
            "credits_total": round(sum(r.get("credits") or 0 for r in v), 4), "credits_mean": mean([r.get("credits") or 0 for r in v]),
            "ai_calls_total": sum(r.get("ai_calls") or 0 for r in v),
            "eval_credits_total": round(sum(r.get("eval_credits") or 0 for r in v), 4),
            "eval_secs_median": median([r.get("eval_secs") for r in v if not r.get("dedup_of")]),
            "dedup": sum(bool(r.get("dedup_of")) for r in v),
            "ref_role_f1": mean([(r.get("ref") or {}).get("role_macro_f1") for r in ok]),
            "ref_heading_f1": mean([(r.get("ref") or {}).get("heading_f1") for r in ok]),
            "ref_reading_order": mean([(r.get("ref") or {}).get("order") for r in ok]),
            "ref_n": sum(bool(r.get("ref")) for r in ok)}


def reference_scores(r: dict, doc: dict) -> None:
    if not doc.get("ref") or not r.get("output"):
        return
    pdf = RUNS / r["config"] / doc["id"] / "remediated.pdf"
    cache = RUNS / r["config"] / doc["id"] / "reference.json"
    if not cache.exists():
        p = subprocess.run(["uv", "run", "--quiet", "python", str(fe.HERE / "score_reference.py"), str(pdf), doc["ref"]],
                           cwd=ROOT / "pdfeval", capture_output=True, text=True)
        if p.returncode != 0:
            r["ref_error"] = p.stderr[-300:]
            return
        cache.write_text(p.stdout)
    r["ref"] = jl(cache)


def stage_groups(r: dict) -> dict:
    g = defaultdict(float)
    for a, s in r["stage_s"].items():
        key = {"rapidocr": "ocr", "paddleocr": "ocr", "tesseract_ocr": "ocr", "formula_recognition": "formulas",
               "llm_refine": "genai_structure", "genai_tables": "genai_tables", "genai_alt_text": "genai_figures",
               "genai_long_description": "genai_figures", "genai_title": "genai_title", "verapdf": "validation",
               "structural_checks": "validation", "conformance_gate": "write", "pikepdf_struct_writer": "write",
               "tableformer_tables": "tables_local", "contrast_repair": "enrich_rules", "rule_semantics": "enrich_rules",
               "rule_based": "structure_rules", "pdfminer_grounded": "layout", "pikepdf_parser": "parse",
               "existing_tags": "structure_rules"}.get(a, "tool_or_other")
        g[key] += s
    return {k: round(v, 2) for k, v in g.items()}


def ocr_f1(pdf: Path, ref: Path) -> dict:
    import pypdfium2 as pdfium, re as _re
    W = _re.compile(r"\w+", _re.U)
    U = _re.compile("[äöüÄÖÜß]")

    def words(p):
        doc = pdfium.PdfDocument(str(p))
        out = Counter()
        for i in range(len(doc)):
            out.update(w.lower() for w in W.findall(doc[i].get_textpage().get_text_bounded()))
        return out
    a, b = words(ref), words(pdf)
    tp = sum((a & b).values())
    p, r = tp / max(1, sum(b.values())), tp / max(1, sum(a.values()))
    au = Counter({k: v for k, v in a.items() if U.search(k)})
    return {"f1": round(2 * p * r / (p + r), 4) if p + r else 0.0, "precision": round(p, 4), "recall": round(r, 4),
            "umlaut_recall": round(sum((au & b).values()) / max(1, sum(au.values())), 4)}


def items_of(rep: dict) -> dict:
    out = {}
    for q in rep.get("requirements") or []:
        for x in q.get("rules") or []:
            for it in ((x.get("semantic") or {}).get("items") or []):
                if it.get("median") is not None:
                    out[(x["rule_id"], it["item_id"])] = it["median"]
    return out


def repeats() -> dict:
    out = {}
    for kind, sub in (("A_judge", "_repA"), ("B_sample", "_repB")):
        per = {}
        for dd in sorted((RUNS / sub).glob("*")):
            reps = []
            for e in sorted(dd.glob("*/eval.json")) + sorted(dd.glob("*/eval/eval.json")):
                rep = report_of(e.parent)
                if rep:
                    x = {}
                    add_report(x, rep)
                    x["items_map"] = items_of(rep)
                    x["rules"] = {r["rule_id"]: r.get("score") for q in rep["requirements"] for r in q["rules"] if r["test_type"] == "S"}
                    reps.append(x)
            if len(reps) < 2:
                continue
            Q = [r["Q"] for r in reps]
            S = [r["S"] for r in reps if r["S"] is not None]
            reqs = set().union(*[set(k for k, v in r["req"].items() if v["a"]) for r in reps])
            changed = [k for k in sorted(reqs) if len({r["req"].get(k, {}).get("a") for r in reps}) > 1]
            res = {"n": len(reps), "T": sorted({r["T"] for r in reps}), "Q": Q, "S": S, "Q_range": round(max(Q) - min(Q), 4),
                   "S_range": round(max(S) - min(S), 4) if S else None, "Q_sd": round(st.pstdev(Q), 4),
                   "status": [r["conf"] for r in reps], "applicable_assessed": len(reqs), "changed_assessment": changed,
                   "changed_core": [k for k in changed if CORE and CORE.get(k) == "core"]}
            if kind == "A_judge":
                common = set.intersection(*[set(r["items_map"]) for r in reps])
                same = sum(len({r["items_map"][k] for r in reps}) == 1 for k in common)
                within1 = sum(max(r["items_map"][k] for r in reps) - min(r["items_map"][k] for r in reps) <= 1 for k in common)
                passflip = sum(len({r["items_map"][k] >= 3 for r in reps}) > 1 for k in common)
                res.update({"items_common": len(common), "items_identical": same, "items_within1": within1, "items_pass_flip": passflip})
            per[dd.name] = res
        if per:
            sds = [v["Q_sd"] for v in per.values()]
            out[kind] = {"docs": per, "pooled_sd_Q": round((sum(s * s for s in sds) / len(sds)) ** 0.5, 4),
                         "max_range_Q": max(v["Q_range"] for v in per.values())}
            if kind == "A_judge":
                ic = sum(v["items_common"] for v in per.values())
                out[kind]["items"] = {"common": ic, "identical": sum(v["items_identical"] for v in per.values()),
                                      "within1": sum(v["items_within1"] for v in per.values()),
                                      "pass_flip": sum(v["items_pass_flip"] for v in per.values())}
    return out


def judge2(main_rows: dict) -> dict:
    per, pairs, rules_pairs = {}, [], []
    for dd in sorted((RUNS / "_judge2").glob("*")):
        e = jl(dd / "eval.json")
        rep2 = report_of(dd)
        if not rep2 or not e:
            continue
        base = fe.judged_pdf("auto", dd.name)
        src = base.parent.parent.name if base else "auto"
        rep1 = report_of(RUNS / src / dd.name / "eval")
        if not rep1:
            continue
        i1, i2 = items_of(rep1), items_of(rep2)
        common = sorted(set(i1) & set(i2))
        pairs += [(i1[k], i2[k], k[0]) for k in common]
        r1 = {r["rule_id"]: r.get("score") for q in rep1["requirements"] for r in q["rules"] if r["test_type"] == "S" and r.get("score") is not None}
        r2 = {r["rule_id"]: r.get("score") for q in rep2["requirements"] for r in q["rules"] if r["test_type"] == "S" and r.get("score") is not None}
        rules_pairs += [(r1[k], r2[k]) for k in set(r1) & set(r2)]
        a, b = {}, {}
        add_report(a, rep1); add_report(b, rep2)
        per[dd.name] = {"S_deepseek": a["S"], "S_gemma3": b["S"], "Q_deepseek": a["Q"], "Q_gemma3": b["Q"], "items": len(common),
                        "status": [a["conf"], b["conf"]], "sha_equal": (rep1.get("input") or {}).get("sha256") == (rep2.get("input") or {}).get("sha256")}
    if not pairs:
        return {}
    exact = sum(x == y for x, y, _ in pairs)
    w1 = sum(abs(x - y) <= 1 for x, y, _ in pairs)
    passagree = sum((x >= 3) == (y >= 3) for x, y, _ in pairs)
    mad = st.mean(abs(x - y) for x, y, _ in pairs)
    bias = st.mean(y - x for x, y, _ in pairs)
    out = {"docs": per, "items": len(pairs), "exact": exact, "within1": w1, "pass_agree": passagree, "mean_abs_diff": round(mad, 3),
           "mean_diff_gemma3_minus_deepseek": round(bias, 3), "weighted_kappa": wkappa([(int(x), int(y)) for x, y, _ in pairs])}
    try:
        from scipy.stats import spearmanr, kendalltau
        out["spearman_items"] = round(float(spearmanr([x for x, _, _ in pairs], [y for _, y, _ in pairs]).statistic), 3)
        s1 = [v["S_deepseek"] for v in per.values() if v["S_deepseek"] is not None and v["S_gemma3"] is not None]
        s2 = [v["S_gemma3"] for v in per.values() if v["S_deepseek"] is not None and v["S_gemma3"] is not None]
        out["kendall_S_docs"] = round(float(kendalltau(s1, s2).statistic), 3)
    except Exception as ex:
        out["stats_error"] = str(ex)
    by_rule = defaultdict(list)
    for x, y, r in pairs:
        by_rule[r].append(abs(x - y))
    out["worst_rules"] = sorted(((r, round(st.mean(v), 2), len(v)) for r, v in by_rule.items() if len(v) >= 3), key=lambda t: -t[1])[:6]
    return out


def wkappa(pairs, k=5):
    n = len(pairs)
    if not n:
        return None
    obs = [[0] * k for _ in range(k)]
    for a, b in pairs:
        obs[a][b] += 1
    ra = [sum(obs[i]) / n for i in range(k)]
    cb = [sum(obs[i][j] for i in range(k)) / n for j in range(k)]
    w = lambda i, j: ((i - j) ** 2) / ((k - 1) ** 2)
    po = sum(w(i, j) * obs[i][j] / n for i in range(k) for j in range(k))
    pe = sum(w(i, j) * ra[i] * cb[j] for i in range(k) for j in range(k))
    return round(1 - po / pe, 3) if pe else None


def robustness(groups: dict) -> dict:
    """Sensitivity of Q and of the conformance status to alpha, weights, thresholds and the cap (pdfeval scoring)."""
    from pdfeval.catalog import load_scoring
    from pdfeval.runner import report_rows
    from pdfeval.scoring import compute, conformance, kendall_tau
    cfg = load_scoring()
    reps = {}
    for cname, rows in groups.items():
        for d, r in rows.items():
            rd = RUNS / cname / d / "eval"
            rep = report_of(rd)
            if r.get("substituted"):
                rep = next((jl(x) for x in sorted((RUNS / "_subst" / cname / d / "eval").glob("*.report.json"))), rep)
            if rep:
                reps[(cname, d)] = (report_rows(rep), (rep.get("integrity") or {}).get("status") == "integrity_failed",
                                    (rep.get("semantic") or {}).get("skipped"))
    grid = []
    base_q = {k: compute(v[0], cfg, v[1], s_skipped=bool(v[2]))["Q"] for k, v in reps.items()}
    cfgs = sorted({k[0] for k in reps})

    def cfg_rank(qmap):
        means = {c: st.mean([q for (cc, _), q in qmap.items() if cc == c and q is not None]) for c in cfgs}
        return [c for c, _ in sorted(means.items(), key=lambda kv: -kv[1])], means

    base_rank, base_means = cfg_rank(base_q)
    for a in (0.3, 0.5, 0.7):
        for wc in (2.0, 3.0, 5.0):
            qm = {k: compute(v[0], cfg, v[1], alpha=a, weights={"core": wc, "supplemental": 1.0}, s_skipped=bool(v[2]))["Q"] for k, v in reps.items()}
            rk, means = cfg_rank(qm)
            doc_taus = []
            for c in cfgs:
                ds = [d for (cc, d) in reps if cc == c and base_q[(cc, d)] is not None and qm[(cc, d)] is not None]
                r0 = [d for d in sorted(ds, key=lambda d: (-base_q[(c, d)], d))]
                r1 = [d for d in sorted(ds, key=lambda d: (-qm[(c, d)], d))]
                if len(ds) > 2:
                    doc_taus.append(kendall_tau(r1, r0))
            grid.append({"alpha": a, "core_weight": wc, "config_ranking": rk, "ranking_equal": rk == base_rank,
                         "config_tau": kendall_tau(rk, base_rank), "doc_tau_min": round(min(doc_taus), 3) if doc_taus else None,
                         "doc_tau_mean": round(st.mean(doc_taus), 3) if doc_taus else None,
                         "means": {c: round(m, 4) for c, m in means.items()}})
    # without the blocker/integrity cap
    old_cap = (cfg.blocker_cap, cfg.integrity_cap) if hasattr(cfg, "blocker_cap") else None
    nocap = None
    try:
        cfg.blocker_cap, cfg.integrity_cap = 1.0, 1.0
        qn = {k: compute(v[0], cfg, v[1], s_skipped=bool(v[2]))["Q"] for k, v in reps.items()}
        rk, means = cfg_rank(qn)
        nocap = {"config_ranking": rk, "ranking_equal": rk == base_rank, "means": {c: round(m, 4) for c, m in means.items()},
                 "note": "S of capped files is missing (semantic part skipped), so Q without cap uses T alone there"}
    except Exception as ex:
        nocap = {"error": str(ex)}
    finally:
        if old_cap:
            cfg.blocker_cap, cfg.integrity_cap = old_cap
    # conformance thresholds
    base_c = dict(cfg.conformance)
    ref = {k: conformance(v[0], cfg) for k, v in reps.items()}
    th = []
    for dm, dn, sm in itertools.product([0.90, 0.95, 0.98], [0.70, 0.80, 0.90], [0.40, 0.50, 0.60]):
        cfg.conformance = {**base_c, "d_met": dm, "d_minor": dn, "s_minor": sm}
        res = {k: conformance(v[0], cfg) for k, v in reps.items()}
        th.append({"d_met": dm, "d_minor": dn, "s_minor": sm, "changed": sum(res[k] != ref[k] for k in reps),
                   "counts": dict(Counter(res.values()))})
    cfg.conformance = base_c
    rank = {"baseline_not_met": 0, "baseline_incomplete": 1, "baseline_met_with_findings": 2, "baseline_met": 3, "baseline_met_plus": 4}
    pairs = [(base_q[k], rank.get(ref[k], 0)) for k in reps if base_q[k] is not None]
    conc = sum((a - c) * (b - d) > 0 for (a, b), (c, d) in itertools.combinations(pairs, 2))
    disc = sum((a - c) * (b - d) < 0 for (a, b), (c, d) in itertools.combinations(pairs, 2))
    return {"reports": len(reps), "configs": cfgs, "default_ranking": base_rank, "default_means": {c: round(m, 4) for c, m in base_means.items()},
            "grid": grid, "no_cap": nocap, "thresholds": th, "threshold_settings_without_change": sum(t["changed"] == 0 for t in th),
            "threshold_max_changed": max(t["changed"] for t in th), "reference_status": dict(Counter(ref.values())),
            "q_status_concordance": {"concordant": conc, "discordant": disc}}


def main() -> None:
    docs = [d for d in fe.DOCS]
    groups: dict[str, dict] = defaultdict(dict)
    allrows = []
    for d in docs:
        for c in list(fe.CONFIGS):
            r = row(c, d)
            if r:
                reference_scores(r, d)
                if d["group"] == "variant" and r.get("output") and d.get("text_from"):
                    r["ocr"] = ocr_f1(RUNS / c / d["id"] / "remediated.pdf", Path(d["text_from"]))
                r["stage_groups"] = stage_groups(r)
                key = c if d["group"] in ("main", "excerpt") else f"{c}@{d['group']}"
                groups[key][d["id"]] = r
                allrows.append(r)
    # GPT.pdf: the final code leaves an empty Sect on p. 13 (tableformer_tables) without genai_tables. baseline uses
    # the baseline output of 2026-11-21 (run-41d13267cdae), evaluated the same way; baseline_title, figures and
    # abl_no_refine have no earlier output, so GPT is left out of these rows.
    S_sub = {}
    sub = RUNS / "_subst" / "baseline" / "GPT"
    if "GPT" in groups.get("baseline", {}) and (sub / "eval").exists():
        r = groups["baseline"]["GPT"]
        S_sub["baseline_GPT_final"] = {k: r.get(k) for k in ("T", "S", "Q", "conf", "verapdf_compliant", "wall_s")}
        rep = next((jl(x) for x in sorted((sub / "eval").glob("*.report.json"))), None)
        m = jl(sub / "manifest_2111.json") or {}
        if rep:
            for k in ("T", "S", "Q", "conf", "conf_strict", "blockers", "integrity", "items", "not_met", "not_met_core", "req", "vera_eval"):
                r.pop(k, None)
            add_report(r, rep)
            met = m.get("metrics") or {}
            r.update({"verapdf_compliant": met.get("verapdf_compliant"), "verapdf_failed_rules": met.get("verapdf_failed_rules"),
                      "fingerprint": fe.fingerprint(sub / "remediated.pdf"), "substituted": "baseline output of 2026-11-21 (run-41d13267cdae)"})
            r["ref"] = None
            S_sub["baseline_GPT_used"] = {k: r.get(k) for k in ("T", "S", "Q", "conf", "verapdf_compliant", "verapdf_failed_rules")}
    for c in ("baseline_title", "figures", "abl_no_refine"):
        if "GPT" in groups.get(c, {}):
            S_sub[f"{c}_GPT_excluded"] = {k: groups[c]["GPT"].get(k) for k in ("T", "S", "Q", "conf")}
            del groups[c]["GPT"]
    orig = {}
    for d in docs:
        rep = report_of(RUNS / "_original" / d["id"])
        if rep:
            x = {"doc": d["id"], "group": d["group"]}
            add_report(x, rep)
            x["eval_credits"] = (jl(RUNS / "_original" / d["id"] / "eval.json") or {}).get("credits")
            orig[d["id"]] = x
    g = lambda c, grp=("main", "excerpt"): {k: v for k, v in groups.get(c, {}).items() if v["group"] in grp}
    S = {"environment": jl(RES / "environment.json"), "configs": {}, "configs_main": {}, "configs_excerpt": {}, "gpt_substitution": S_sub}
    for c in groups:
        S["configs"][c] = summarize(groups[c])
        S["configs_main"][c] = summarize({k: v for k, v in groups[c].items() if v["group"] == "main"})
        S["configs_excerpt"][c] = summarize({k: v for k, v in groups[c].items() if v["group"] == "excerpt"})
    S["originals"] = {grp: summarize_orig([v for v in orig.values() if v["group"] == grp]) for grp in ("main", "excerpt", "variant", "control")}
    # pipeline comparison (44 docs)
    pairs = [("auto", "baseline"), ("hybrid", "baseline"), ("figures", "baseline"), ("baseline_title", "baseline"),
             ("figures", "baseline_title"), ("hybrid", "figures"), ("auto", "hybrid")]
    S["paired_44"] = {f"{a}-{b}": paired(g(a), g(b)) for a, b in pairs}
    S["paired_44_T"] = {f"{a}-{b}": paired(g(a), g(b), "T") for a, b in pairs}
    S["paired_main"] = {f"{a}-{b}": paired(g(a, ("main",)), g(b, ("main",))) for a, b in pairs}
    S["paired_excerpt"] = {f"{a}-{b}": paired(g(a, ("excerpt",)), g(b, ("excerpt",))) for a, b in pairs}
    # router vs oracle
    S["router"] = router(g)
    # GenAI tasks: only documents where the GenAI step made calls
    S["tasks"] = tasks(g)
    # tools (14 main docs)
    S["tools_vs"] = {}
    for t in fe.T_ORDER:
        for b in ("baseline", "auto"):
            S["tools_vs"][f"{b}-{t}"] = paired(g(b, ("main",)), g(t, ("main",)))
    # model comparison
    S["model_g3"] = {"hybrid-hybrid_g3": paired(g("hybrid", ("main",)), g("hybrid_g3", ("main",))),
                     "hybrid-hybrid_g3_S": paired(g("hybrid", ("main",)), g("hybrid_g3", ("main",)), "S"),
                     "req_diffs": req_diffs(g("hybrid", ("main",)), g("hybrid_g3", ("main",)))}
    S["determinism_auto_vs_route"] = determinism(g)
    S["discrimination"] = discrimination(orig, g)
    S["repeats"] = repeats()
    S["judge2"] = judge2(g("auto", ("main",)))
    rob_groups = {c: g(c) for c in fe.P_ORDER if c != "preserve"}
    S["robustness_pipelines"] = robustness(rob_groups)
    S["robustness_tools"] = robustness({c: g(c, ("main",)) for c in ["baseline", "auto"] + fe.T_ORDER})
    S["stage_time"] = stage_time(g)
    S["validator_agreement"] = validator_agreement()
    S["costs"] = costs(allrows, orig)
    S["variants"] = {d: {k: v.get(k) for k in ("status", "route", "verapdf_compliant", "verapdf_failed_rules", "T", "S", "Q", "conf", "wall_s", "peak_rss_mb", "ocr", "integrity")}
                     for d, v in groups.get("auto@variant", {}).items()}
    S["controls"] = {d: {k: v.get(k) for k in ("status", "route", "verapdf_compliant", "T", "S", "Q", "conf", "integrity", "wall_s")}
                     for d, v in groups.get("auto@control", {}).items()}
    S["controls_original"] = {d: {k: v.get(k) for k in ("T", "S", "Q", "conf")} for d, v in orig.items() if v["group"] == "control"}
    (RES / "summary.json").write_text(json.dumps(S, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    keys = ["config", "doc", "group", "status", "route", "rc", "wall_s", "peak_rss_mb", "credits", "ai_calls", "verapdf_compliant",
            "verapdf_failed_rules", "T", "S", "Q", "conf", "integrity", "dedup_of", "eval_secs", "eval_credits", "not_met_core"]
    with open(RES / "runs.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(keys)
        for r in allrows:
            w.writerow([";".join(r[k]) if isinstance(r.get(k), list) else r.get(k) for k in keys])
    print("written", RES / "summary.json")


def summarize_orig(v):
    return {"n": len(v), "T": mean([x["T"] for x in v]), "S": mean([x["S"] for x in v]), "Q": mean([x["Q"] for x in v]),
            "capped": sum(x["Q"] == 0.4 for x in v), "conf": dict(Counter(x["conf"] for x in v)),
            "vera_compliant": sum(bool(x.get("vera_eval")) for x in v), "blockers": dict(Counter(b for x in v for b in x["blockers"])),
            "eval_credits": round(sum(x.get("eval_credits") or 0 for x in v), 4)}


def router(g) -> dict:
    cands = ["baseline", "baseline_title", "figures", "hybrid", "preserve"]
    auto = g("auto")
    hits, qhits, regrets, rows, routes = 0, 0, [], {}, Counter()
    for d, a in auto.items():
        routes[a.get("route")] += 1
        opts = {c: g(c).get(d) for c in cands if g(c).get(d) and g(c)[d].get("output")}
        if not opts:
            continue
        best = None
        for c, r in opts.items():
            if best is None or better(r, opts[best]) > 0:
                best = c
        chosen = a.get("route")
        hit = chosen == best or (chosen in opts and better(opts[chosen], opts[best]) == 0)
        qhit = chosen in opts and better(opts[chosen], opts[best], use_cost=False) >= 0
        hits += hit
        qhits += qhit
        qb, qa = opts[best].get("Q"), a.get("Q")
        reg = round(qb - qa, 4) if qb is not None and qa is not None else None
        if reg is not None:
            regrets.append(max(reg, 0))
        rows[d] = {"route": chosen, "oracle": best, "hit": hit, "quality_hit": qhit, "regret_Q": reg, "Q_auto": qa, "Q_oracle": qb,
                   "group": a.get("group")}
    return {"routes": dict(routes), "n": len(rows), "hits": hits, "quality_hits": qhits,
            "quality_hits_main": sum(r["quality_hit"] for r in rows.values() if r["group"] == "main"),
            "misses_quality": {d: r for d, r in rows.items() if not r["quality_hit"]}, "regret_mean": mean(regrets), "regret_max": max(regrets, default=None),
            "misses": {d: r for d, r in rows.items() if not r["hit"]},
            "auto_vs_always": {c: {"Q_wlt": wlt_q(auto, g(c)), "rule_wlt": rule_wlt(auto, g(c))} for c in ("hybrid", "baseline", "figures")}}


def tasks(g) -> dict:
    out = {}
    spec = [("title", "baseline_title", "baseline", "genai_title", None),
            ("alt_text", "figures", "baseline_title", "genai_alt_text", None),
            ("refine", "hybrid", "abl_no_refine", "llm_refine", None),
            ("tables", "hybrid", "abl_no_tables", "genai_tables", None),
            ("formulas", "hybrid", "abl_pp_formula", "formula_recognition", None)]
    for name, a, b, adapter, _ in spec:
        A, B = g(a), g(b)
        active = {d: A[d] for d in A if d in B and (A[d]["stage_calls"].get(adapter, 0) > 0)}
        Bs = {d: B[d] for d in active}
        res = {"docs_active": len(active), "docs_compared": sorted(active), "Q": paired(active, Bs), "S": paired(active, Bs, "S"),
               "T": paired(active, Bs, "T"),
               "vera_compliant": [sum(bool(r.get("verapdf_compliant")) for r in active.values()), sum(bool(r.get("verapdf_compliant")) for r in Bs.values())],
               "identical_output": sum(active[d].get("fingerprint") == Bs[d].get("fingerprint") for d in active),
               "req_diffs": req_diffs(active, Bs),
               "credits": [round(sum(r.get("credits") or 0 for r in active.values()), 4), round(sum(r.get("credits") or 0 for r in Bs.values()), 4)],
               "wall_s": [round(sum(r.get("wall_s") or 0 for r in active.values()), 1), round(sum(r.get("wall_s") or 0 for r in Bs.values()), 1)],
               "stage_s": round(sum(r["stage_s"].get(adapter, 0) for r in active.values()), 1),
               "calls": sum(r["stage_calls"].get(adapter, 0) for r in active.values())}
        out[name] = res
    return out


def req_diffs(A: dict, B: dict) -> dict:
    """Per requirement: mean score difference (t and s) and assessment changes A vs B on common documents."""
    out = defaultdict(lambda: {"better": 0, "worse": 0, "dt": [], "ds": []})
    order = {"not_met": 0, "minor": 1, "met": 2}
    for d in A:
        if d not in B or not A[d].get("req") or not B[d].get("req"):
            continue
        for rid, x in A[d]["req"].items():
            y = B[d]["req"].get(rid)
            if not y:
                continue
            if x["a"] in order and y["a"] in order and x["a"] != y["a"]:
                out[rid]["better" if order[x["a"]] > order[y["a"]] else "worse"] += 1
            if x["t"] is not None and y["t"] is not None:
                out[rid]["dt"].append(x["t"] - y["t"])
            if x["s"] is not None and y["s"] is not None:
                out[rid]["ds"].append(x["s"] - y["s"])
    res = {}
    for rid, v in out.items():
        dt, ds = mean(v["dt"]), mean(v["ds"])
        if v["better"] or v["worse"] or (dt and abs(dt) >= 0.01) or (ds and abs(ds) >= 0.05):
            res[rid] = {"better": v["better"], "worse": v["worse"], "dt": dt, "ds": ds, "n_s": len(v["ds"])}
    return dict(sorted(res.items(), key=lambda kv: -(kv[1]["better"] + kv[1]["worse"])))


def determinism(g) -> dict:
    auto = g("auto")
    same = diff = 0
    lst = []
    for d, a in auto.items():
        rr = g(a.get("route") or "").get(d) if a.get("route") else None
        if not rr or not a.get("fingerprint"):
            continue
        if rr.get("fingerprint") == a["fingerprint"]:
            same += 1
        else:
            diff += 1
            lst.append((d, a.get("route")))
    return {"same_content": same, "different": diff, "different_docs": lst}


def discrimination(orig, g) -> dict:
    auto = g("auto")
    pairs = [(orig[d]["Q"], auto[d]["Q"]) for d in auto if d in orig and orig[d].get("Q") is not None and auto[d].get("Q") is not None]
    tp = [(orig[d]["T"], auto[d]["T"]) for d in auto if d in orig and orig[d].get("T") is not None and auto[d].get("T") is not None]
    return {"n": len(pairs), "Q_orig_mean": mean([a for a, _ in pairs]), "Q_auto_mean": mean([b for _, b in pairs]),
            "auto_higher_Q": sum(b > a for a, b in pairs), "T_orig_mean": mean([a for a, _ in tp]), "T_auto_mean": mean([b for _, b in tp]),
            "auto_higher_T": sum(b > a for a, b in tp), "orig_capped": sum(a == 0.4 for a, _ in pairs),
            "orig_status": dict(Counter(orig[d]["conf"] for d in auto if d in orig)),
            "orig_tagged_uncapped": {d: (orig[d]["Q"], auto[d].get("Q")) for d in auto if d in orig and orig[d]["Q"] != 0.4}}


def stage_time(g) -> dict:
    out = {}
    for c in fe.P_ORDER + fe.T_ORDER + ["hybrid_g3"]:
        rows = list(g(c).values())
        if not rows:
            continue
        tot = defaultdict(float)
        for r in rows:
            for k, v in r["stage_groups"].items():
                tot[k] += v
        s = sum(tot.values()) or 1
        out[c] = {"total_s": round(s, 1), "share": {k: round(v / s, 3) for k, v in sorted(tot.items(), key=lambda kv: -kv[1])}}
    return out


def validator_agreement() -> dict:
    """Own deterministic rules vs the veraPDF-mapped rule of the same requirement, over all evaluated reports."""
    m = Counter()
    by_req = defaultdict(Counter)
    n = 0
    for e in RUNS.rglob("eval.json"):
        x = jl(e) or {}
        if x.get("dedup_of") or not x.get("report") or x.get("kind") not in ("original", "output"):
            continue
        rep = jl(e.parent / x["report"])
        if not rep:
            continue
        n += 1
        for q in rep.get("requirements") or []:
            v = [r for r in q["rules"] if r["rule_id"].endswith("-V1") and r["status"] in ("pass", "fail")]
            own = [r for r in q["rules"] if r["test_type"] == "D" and not r["rule_id"].endswith("-V1") and r["status"] in ("pass", "fail")]
            if not v or not own:
                continue
            o = "fail" if any(r["status"] == "fail" for r in own) else "pass"
            k = (o, v[0]["status"])
            m[k] += 1
            by_req[q["id"]][k] += 1
    agree = m[("pass", "pass")] + m[("fail", "fail")]
    tot = sum(m.values())
    return {"reports": n, "pairs": tot, "agree": agree, "own_fail_vera_pass": m[("fail", "pass")], "own_pass_vera_fail": m[("pass", "fail")],
            "both_fail": m[("fail", "fail")], "both_pass": m[("pass", "pass")],
            "by_requirement": {r: {"own_fail_vera_pass": c[("fail", "pass")], "own_pass_vera_fail": c[("pass", "fail")], "both_fail": c[("fail", "fail")],
                                   "both_pass": c[("pass", "pass")]} for r, c in sorted(by_req.items())}}


def costs(allrows, orig) -> dict:
    ev = list(RUNS.rglob("eval.json"))
    tot = sum((jl(p) or {}).get("credits") or 0 for p in ev if not (jl(p) or {}).get("dedup_of"))
    secs = [(jl(p) or {}).get("secs") for p in ev if not (jl(p) or {}).get("dedup_of") and (jl(p) or {}).get("secs")]
    return {"remediation_credits": round(sum(r.get("credits") or 0 for r in allrows), 4),
            "evaluation_credits": round(tot, 4), "evaluations": len(ev),
            "evaluations_dedup": sum(bool((jl(p) or {}).get("dedup_of")) for p in ev),
            "eval_secs_median": median(secs), "eval_secs_total": round(sum(secs), 1),
            "runs": len(allrows), "remediation_wall_s_total": round(sum(r.get("wall_s") or 0 for r in allrows), 1)}


if __name__ == "__main__":
    main()
