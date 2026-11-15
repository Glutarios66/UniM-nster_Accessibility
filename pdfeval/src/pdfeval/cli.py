"""Kommandozeile: evaluate, batch, compare, sensitivity, catalog, mutations, agreement."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="pdfeval – Evaluation beliebiger PDFs gegen die 43 synthetisierten Barrierefreiheitsanforderungen.")
cat_app = typer.Typer(help="Regelkatalog anzeigen und prüfen.")


def _load_dotenv() -> None:
    """Liest KEY=VALUE aus der ersten .env im Arbeitsverzeichnis oder bis zu zwei Ebenen darüber.
    Bereits gesetzte Umgebungsvariablen haben Vorrang; Werte werden nie ausgegeben."""
    import os
    here = Path.cwd()
    for d in (here, here.parent, here.parent.parent):
        f = d / ".env"
        if f.is_file():
            for line in f.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
            return


@app.callback()
def _init() -> None:
    _load_dotenv()
app.add_typer(cat_app, name="catalog")


def _eval_opts(provider, model, allow_external, generator_model, no_verapdf, standard="auto", depth="quick",
               semantic_when_capped=None):
    return dict(provider=provider, model=model, allow_external=allow_external, generator_model=generator_model,
                use_verapdf=not no_verapdf, standard=standard, depth=depth, semantic_when_capped=semantic_when_capped)


ProviderOpt = typer.Option(None, help="GenAI-Provider: anthropic | ollama | unigpt | litellm (sonst nur technischer Teil)")
ModelOpt = typer.Option(None, help="Bewertendes Modell, z. B. claude-opus-5-5, qwen2.5vl:7b, gemma-4-31B-it oder DeepSeek-V4-Flash")
ExtOpt = typer.Option(False, "--allow-external", help="Übermittlung von Dokumentinhalten an externe Provider erlauben")
GenOpt = typer.Option(None, help="Erzeugendes Modell (falls bekannt) – Gleichheit mit dem Bewertungsmodell wird gewarnt")
DepthOpt = typer.Option("quick", "--depth", help="GenAI-Bewertung: quick = 1 Lauf je Item, kleinere Stichprobe; "
                        "deep = adaptiv (bis 3 Läufe nur bei Urteilen an der Bestehensgrenze); full = immer 3 Läufe je Item")
StdOpt = typer.Option("auto", "--standard", help="Bewertungsmaßstab: auto (PDF 1.x -> PDF/UA-1, PDF 2.0 -> PDF/UA-2), ua1, ua2")
NoVeraOpt = typer.Option(False, "--no-verapdf", help="veraPDF nicht ausführen (Validator-Regeln werden inconclusive)")


@app.command()
def evaluate(pdf: Path = typer.Argument(..., exists=True, dir_okay=False),
             original: Optional[Path] = typer.Option(None, "--original", exists=True, dir_okay=False, help="Original für die Integritätsprüfung"),
             out: Path = typer.Option(Path("reports"), "--out", "-o"), provider: Optional[str] = ProviderOpt,
             model: Optional[str] = ModelOpt, allow_external: bool = ExtOpt, generator_model: Optional[str] = GenOpt,
             no_verapdf: bool = NoVeraOpt, standard: str = StdOpt, depth: str = DepthOpt, verbose: bool = typer.Option(False, "-v"),
             semantic_when_capped: bool = typer.Option(False, "--semantic-when-capped",
                                                       help="GenAI auch ausführen, wenn ein Deckel Q bereits festlegt"),
             details: bool = typer.Option(False, "--details", help="technische Kennzahlen (Coverage, Items, Score-Hinweise)")):
    """Ein PDF prüfen; schreibt <name>.report.json und <name>.report.html."""
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING)
    from pdfeval.report.render import write_outputs
    from pdfeval.runner import evaluate as run
    rep = run(pdf, original, **_eval_opts(provider, model, allow_external, generator_model, no_verapdf, standard, depth,
                                          semantic_when_capped or None))
    paths = write_outputs(rep, out)
    if not details:
        from pdfeval.report.summary import summary_lines
        for line in summary_lines(json.loads(rep.model_dump_json()), paths, pdf.name):
            typer.echo(line)
        return
    s = rep.scores
    fmt = lambda v: "–" if v is None else f"{v:.3f}"
    typer.echo(f"{pdf.name}: Q={fmt(s['Q'])} ({s['q_status']})  T={fmt(s['T'])}  S={fmt(s['S'])}  "
               f"Coverage core={fmt(s['coverage']['core'])} supp={fmt(s['coverage']['supplemental'])}")
    typer.echo(f"  Status: {rep.headline_status}  (Konformität: {rep.conformance_status}; Integrität: {rep.integrity['status']})")
    typer.echo(f"  GenAI: {rep.semantic['status']}" + (f" – {rep.semantic['unavailable_reason']}" if rep.semantic["unavailable_reason"] else ""))
    b = s.get("S_basis") or {}
    if b.get("items_scored"):
        typer.echo(f"  S beruht auf {b['items_scored']} Items ({b['items_genai']} GenAI, {b['items_deterministic']} deterministisch; "
                   f"{b['items_borderline']} an der Bestehensgrenze, {b['items_repeated']} wiederholt)")
    if rep.semantic.get("skipped"):
        typer.echo(f"  GenAI übersprungen: {rep.semantic['skipped']}")
    for n in s["notes"]:
        typer.echo(f"  Hinweis: {n}")
    typer.echo(f"  Bericht: {paths['html']}  |  {paths['json']}")


@app.command()
def batch(inputs: list[Path] = typer.Argument(..., help="PDF-Dateien oder Verzeichnisse"), out: Path = typer.Option(Path("reports"), "--out", "-o"),
          csv_name: str = typer.Option("batch.csv", "--csv"), provider: Optional[str] = ProviderOpt, model: Optional[str] = ModelOpt,
          allow_external: bool = ExtOpt, no_verapdf: bool = NoVeraOpt, standard: str = StdOpt, depth: str = DepthOpt, sensitivity: bool = typer.Option(True, help="Sensitivitätsanalyse anhängen")):
    """Mehrere PDFs prüfen; CSV-Export und Sensitivitätsanalyse der Rangfolge."""
    from pdfeval.catalog import load_scoring
    from pdfeval.report.render import batch_csv, write_outputs
    from pdfeval.runner import evaluate as run, report_rows
    from pdfeval.scoring import sensitivity as sens
    files = []
    for p in inputs:
        files.extend(sorted(p.rglob("*.pdf")) if p.is_dir() else [p])
    reports = []
    for f in files:
        try:
            rep = run(f, **_eval_opts(provider, model, allow_external, None, no_verapdf, standard, depth))
        except Exception as exc:  # Datei unlesbar -> im Batch melden, nicht verschlucken
            typer.echo(f"  FEHLER {f}: {type(exc).__name__}: {exc}", err=True)
            continue
        write_outputs(rep, out)
        data = json.loads(rep.model_dump_json())
        reports.append(data)
        from pdfeval.report.summary import batch_line
        typer.echo(batch_line(data, f.name))
    out.mkdir(parents=True, exist_ok=True)
    batch_csv(reports, out / csv_name)
    typer.echo(f"CSV: {out / csv_name}")
    if sensitivity and len(reports) > 1:
        for r in reports:
            r["_req_rows"] = report_rows(r)
        res = sens(reports, load_scoring())
        (out / "sensitivity.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        typer.echo(f"Sensitivität: Rangfolge ändert sich {'in mindestens einer Konfiguration' if res['any_ranking_change'] else 'in keiner Konfiguration'} "
                   f"({out / 'sensitivity.json'})")


@app.command()
def compare(before: Path = typer.Argument(..., exists=True), after: Path = typer.Argument(..., exists=True),
            out: Path = typer.Option(Path("reports"), "--out", "-o"), provider: Optional[str] = ProviderOpt, model: Optional[str] = ModelOpt,
            allow_external: bool = ExtOpt, no_verapdf: bool = NoVeraOpt, standard: str = StdOpt, depth: str = DepthOpt,
            semantic_after_only: bool = typer.Option(False, "--semantic-after-only",
                                                     help="semantische (KI-)Prüfung nur für das nachher-PDF; das "
                                                          "Original wird nur technisch geprüft (halbe Kosten)")):
    """Vorher/Nachher-Vergleich (z. B. vor und nach Remediation) mit Differenz je Anforderung und Integritätsprüfung."""
    from pdfeval.report.render import compare_markdown, compare_reports, write_outputs
    from pdfeval.runner import evaluate as run
    if semantic_after_only:
        rb = run(before, **_eval_opts("none", None, False, None, no_verapdf, standard, depth))
    else:
        rb = run(before, **_eval_opts(provider, model, allow_external, None, no_verapdf, standard, depth))
    ra = run(after, before, **_eval_opts(provider, model, allow_external, None, no_verapdf, standard, depth))
    write_outputs(rb, out, f"{before.stem}.before")
    write_outputs(ra, out, f"{after.stem}.after")
    cmp = compare_reports(json.loads(rb.model_dump_json()), json.loads(ra.model_dump_json()))
    stem = f"compare_{before.stem}__{after.stem}"
    (out / f"{stem}.json").write_text(json.dumps(cmp, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / f"{stem}.md").write_text(compare_markdown(cmp), encoding="utf-8")
    typer.echo(compare_markdown(cmp).split("\n\n| Anforderung")[0])
    typer.echo(f"verbessert: {cmp['improved']}\nverschlechtert (neu fail): {cmp['regressed']}\n"
               f"jetzt nicht entscheidbar (z. B. neu anwendbare semantische Regel ohne Modell): {cmp['now_inconclusive']}\n"
               f"weiterhin fail: {cmp['still_failing']}\n-> {out / (stem + '.md')}")


@app.command()
def sensitivity(reports: list[Path] = typer.Argument(..., exists=True, help="*.report.json")):
    """Sensitivitätsanalyse über gespeicherte Berichte (α und Gewichte)."""
    from pdfeval.catalog import load_scoring
    from pdfeval.runner import report_rows
    from pdfeval.scoring import sensitivity as sens
    data = [json.loads(p.read_text()) for p in reports]
    for d in data:
        d["_req_rows"] = report_rows(d)
    typer.echo(json.dumps(sens(data, load_scoring()), indent=1))


@cat_app.command("list")
def catalog_list():
    from pdfeval.catalog import default_catalog
    c = default_catalog()
    for r in c.requirements:
        rules = c.rules_for(r.id)
        typer.echo(f"{r.id} [{r.tier}/{r.type}{'/Blocker' if r.blocker else ''}] {r.title_de}: " + ", ".join(x.rule_id for x in rules))
    typer.echo(f"{len(c.requirements)} Anforderungen, {len(c.rules)} Regeln, Katalog {c.catalog_version} ({c.digest})")


@cat_app.command("validate")
def catalog_validate(rules_dir: Optional[Path] = typer.Option(None), requirements: Optional[Path] = typer.Option(None)):
    from pdfeval.catalog import load_catalog
    from pdfeval.checks import base, content, interactive, structure, text  # noqa: F401
    from pdfeval import verapdf  # noqa: F401
    from pdfeval.semantic.inputs import BUILDERS
    c = load_catalog(rules_dir, requirements)
    missing = [r.rule_id for r in c.rules if r.test_type == "D" and r.assessment_logic.implementation not in base.REGISTRY]
    missing += [r.rule_id for r in c.rules if r.test_type == "S" and r.semantic.task not in BUILDERS]
    if missing:
        typer.echo(f"Regeln ohne Implementierung: {missing}")
        raise typer.Exit(1)
    typer.echo(f"OK: {len(c.requirements)} Anforderungen, {len(c.rules)} Regeln, alle Implementierungen vorhanden")


@cat_app.command("schema")
def catalog_schema(out: Path = typer.Option(Path("docs/report.schema.json"))):
    from pdfeval.report.model import Report
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(Report.model_json_schema(), indent=1), encoding="utf-8")
    typer.echo(f"JSON-Schema -> {out}")


@app.command()
def mutations(seeds: list[Path] = typer.Argument(..., exists=True), out: Path = typer.Option(Path("docs/validation"), "--out", "-o"),
              no_verapdf: bool = NoVeraOpt):
    """Mutationstests ausführen und Ergebnistabelle (CSV + Markdown) schreiben."""
    import tempfile
    from pdfeval.validation.mutations import run_suite, write_table
    with tempfile.TemporaryDirectory(prefix="pdfeval-mut-") as td:
        rows = run_suite(list(seeds), Path(td), use_verapdf=not no_verapdf)
    out.mkdir(parents=True, exist_ok=True)
    write_table(rows, out / "mutations.csv", out / "mutations.md")
    ok = [r for r in rows if r.get("status") == "ok"]
    typer.echo(f"{sum(r['detected'] for r in ok)}/{len(ok)} Mutationen erkannt, {sum(r['monotonic'] for r in ok)}/{len(ok)} monoton -> {out}")


@app.command()
def agreement(annotations: Path = typer.Argument(..., exists=True), reports: list[Path] = typer.Argument(..., exists=True)):
    """Übereinstimmung GenAI vs. menschliche Annotation (Spearman, gewichtetes Kappa, Precision/Recall)."""
    from pdfeval.validation.agreement import compute_agreement
    typer.echo(json.dumps(compute_agreement(annotations, reports), indent=1, ensure_ascii=False))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(app())
