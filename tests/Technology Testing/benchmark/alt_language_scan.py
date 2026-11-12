"""Language of stored alt texts (D29), 2026-11-12.

uv run python alt_language_scan.py        (from this directory; reads var/storage/runs and var/bench/runs)

For every stored run with an IR, every Figure alt text written by genai_alt_text or vlm_page_structure is checked
with pdfa11y's own rule (langdetect.alt_language_mismatch: lingua, >= 4 words, confidence >= 0.9 for a language
other than the document /Lang). Runs are grouped by adapter, prompt version and model. No AI calls.
Writes results/alt_language.json.
"""
from __future__ import annotations

import json
import os
from collections import defaultdict
from pathlib import Path

from pdfa11y.adapters.enrich.langdetect import ALT_LANG_MIN_WORDS, WORD_RE, alt_language_mismatch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PURPOSE = {"genai": "alt_text", "vlm_page_structure": "page_structure"}  # alt_source -> AI call purpose
ADAPTER = {"genai": "genai_alt_text", "vlm_page_structure": "vlm_page_structure"}


def main() -> None:
    groups: dict = defaultdict(lambda: {"runs": 0, "alt_texts": 0, "checked": 0, "other_language": 0, "examples": []})
    paths = sorted(ROOT.glob("var/storage/runs/*/ir.json")) + sorted(ROOT.glob("var/bench/runs/*/*/ir.json"))
    done: set = set()  # benchmark folders hold copies of stored runs: count every run_id once
    for irp in paths:
        d = irp.parent
        try:
            ir = json.loads(irp.read_text())
            man = json.loads((d / "manifest.json").read_text())
            calls = json.loads((d / "ai_calls.json").read_text()) if (d / "ai_calls.json").exists() else []
        except (OSError, ValueError):
            continue
        if man.get("run_id") in done:
            continue
        done.add(man.get("run_id"))
        doc_lang = (ir.get("metadata") or {}).get("lang")
        stages = {s["adapter"]: s for s in man.get("stages") or []}
        seen: set = set()
        for el in (ir.get("elements") or {}).values():
            src = (el.get("attributes") or {}).get("alt_source")
            if el.get("role") != "Figure" or not el.get("alt") or src not in PURPOSE:
                continue
            versions = sorted({c.get("prompt_version") for c in calls if c.get("purpose") == PURPOSE[src]} - {None})
            models = ",".join((stages.get(ADAPTER[src], {}).get("usage") or {}).get("models") or []) or "?"
            key = f"{ADAPTER[src]} | {','.join(versions) or '?'} | {models}"
            g = groups[key]
            if key not in seen:
                g["runs"] += 1
                seen.add(key)
            g["alt_texts"] += 1
            alt = el["alt"]
            if len(WORD_RE.findall(alt)) >= ALT_LANG_MIN_WORDS:
                g["checked"] += 1
            if alt_language_mismatch(alt, doc_lang) is not None:
                g["other_language"] += 1
                if len(g["examples"]) < 3:
                    g["examples"].append({"run": d.name, "document_lang": doc_lang, "alt": alt[:100]})
    out = {"rule": "alt_language_mismatch (lingua, >= 4 words, confidence >= 0.9)", "groups": dict(sorted(groups.items()))}
    (HERE / "results" / "alt_language.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    for k, g in out["groups"].items():
        print(f"{k:75} runs={g['runs']:3} alts={g['alt_texts']:5} checked={g['checked']:5} other_language={g['other_language']}")


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
