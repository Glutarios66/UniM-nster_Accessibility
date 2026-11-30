"""Paired refinement benchmark on frozen inputs (production pipelines unchanged).

Commands: prepare OUT; check OUT; run OUT [--doc ID] [--repeats 1..3]; report OUT.
Full matrix: six development documents x two arms x three repeats, run serially with rotated arm order, no
pipeline cache, deterministic evaluation; failed runs are kept.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import unicodedata
import zipfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / 'tests/Technology Testing/benchmark'
SETTINGS = ('PDFA11Y_LLM_PROVIDER', 'PDFA11Y_LLM_MODEL', 'PDFA11Y_VLM_PROVIDER', 'PDFA11Y_VLM_MODEL',
            'PDFA11Y_LLM_EFFORT', 'PDFA11Y_VLM_EFFORT', 'PDFA11Y_OCR_ENGINE', 'PDFA11Y_AI_CONCURRENCY',
            'PDFA11Y_ALLOW_EXTERNAL_AI', 'PDFA11Y_AI_TIMEOUT_S', 'PDFA11Y_AI_MAX_RETRIES')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def sources():
    paths = [p for d in ('src', 'pdfeval/src') for p in (ROOT / d).rglob('*')
             if p.suffix in ('.py', '.yaml', '.json') and '__pycache__' not in p.parts]
    paths += [ROOT / 'pyproject.toml', ROOT / 'uv.lock', ROOT / 'pdfeval/pyproject.toml',
              ROOT / 'pdfeval/uv.lock', Path(__file__).resolve(), BENCH / 'score_reference.py']
    return {str(p.relative_to(ROOT)): sha(p) for p in sorted(set(paths)) if p.is_file()}


def resolve_pdf(name):
    target = unicodedata.normalize('NFC', name)
    matches = [p for p in (ROOT / 'Test Files').iterdir() if unicodedata.normalize('NFC', p.name) == target]
    if not matches:
        matches = [p for p in (ROOT / 'Test Files Mixed').iterdir()
                   if unicodedata.normalize('NFC', p.name) == target]
    if len(matches) != 1:
        raise ValueError(f'PDF missing or ambiguous: {name}')
    return matches[0]


def prepare(out):
    from pdfa11y.infrastructure.settings import get_settings
    from pdfa11y.adapters.ai.stage_adapters import RefineParams
    from pdfa11y.pipeline.config import load_pipeline
    from pdfa11y.pipeline.registry import validate_pipeline
    get_settings()
    if out.exists():
        raise ValueError('Output exists; use check or a new benchmark directory')
    docs = []
    corpus = yaml.safe_load((BENCH / 'corpus.yaml').read_text())
    for d in corpus['documents']:
        if d['split'] != 'dev' or d.get('derived'):
            continue
        p = resolve_pdf(d['file'])
        row = {'id': d['id'], 'category': d['type'], 'path': str(p), 'sha256': sha(p)}
        if d.get('ref'):
            ref = resolve_pdf(d['ref'])
            row.update(reference=str(ref), reference_sha256=sha(ref))
        docs.append(row)
    current = load_pipeline('hybrid')
    current.name = 'refinement_current'
    candidate = current.model_copy(deep=True)
    candidate.name = 'refinement_without_llm'
    candidate.description = 'Controlled ablation: identical to frozen hybrid except rule-based structure replaces llm_refine.'
    step = next(s for s in candidate.steps if s.adapter == 'llm_refine')
    params = RefineParams.model_validate(step.params)
    step.adapter = 'rule_based'
    step.params = params.base.model_copy(update={'sections': params.sections}).model_dump(mode='json')
    for cfg in (current, candidate):
        errors = [i for i in validate_pipeline(cfg, check_capabilities=False) if i.level == 'error']
        if errors:
            raise ValueError(str(errors))
    out.mkdir(parents=True)
    arms = {}
    for name, cfg in [('current', current), ('without_llm', candidate)]:
        p = out / f'{name}.yaml'
        p.write_text(yaml.safe_dump(cfg.model_dump(mode='json'), sort_keys=False))
        arms[name] = {'path': str(p), 'sha256': sha(p)}
    source_hashes = sources()
    with zipfile.ZipFile(out / 'source_snapshot.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in source_hashes:
            archive.write(ROOT / name, name)
    dump(out / 'manifest.json', {'schema': 1, 'documents': docs, 'arms': arms, 'sources': source_hashes,
         'snapshot_sha256': sha(out / 'source_snapshot.zip'),
         'settings': {k: os.environ[k] for k in SETTINGS if k in os.environ},
         'protocol': {'repeats': 3, 'concurrency': 1, 'cache': False, 'evaluation': 'deterministic pdfeval + references',
                      'holdout_used': False, 'manual_review_required': ['alt text', 'tables', 'reading order', 'headings'],
                      'acceptance': 'No integrity/conformance regression; review reference regressions per document; efficiency only after quality review.',
                      'timing': 'pipeline and total wall time separately; no claim of cold OS/model caches',
                      'baseline': 'current frozen hybrid, including current uncommitted corrections'}})
    return {'documents': len(docs), 'planned_runs': len(docs) * 6, 'output': str(out)}


def check(out):
    m = json.loads((out / 'manifest.json').read_text())
    if sources() != m['sources']:
        raise ValueError('Code/dependencies changed since freeze; create a new benchmark instead of mixing results')
    for d in m['documents']:
        if sha(d['path']) != d['sha256']:
            raise ValueError('Input changed: ' + d['id'])
        if d.get('reference') and sha(d['reference']) != d['reference_sha256']:
            raise ValueError('Reference changed: ' + d['id'])
    for arm in m['arms'].values():
        if sha(arm['path']) != arm['sha256']:
            raise ValueError('Frozen pipeline changed')
    if sha(out / 'source_snapshot.zip') != m['snapshot_sha256']:
        raise ValueError('Snapshot changed')
    return m


def invoke(cmd, cwd, env, logfile, timeout=1800):
    with open(logfile, 'w') as log:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return proc.wait(timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            return 124
        except BaseException:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            raise


def run(out, doc, repeats):
    m = check(out)
    selected = [d for d in m['documents'] if not doc or d['id'] == doc]
    if not selected:
        raise ValueError('Unknown document ID')
    env = dict(os.environ, **m['settings'])
    env.update(PDFA11Y_HOME=str(out / 'home'), PDFA11Y_DATABASE_URL='sqlite:///' + str(out / 'home/benchmark.sqlite3'),
               PDFA11Y_AUTO_OUT='off', PDFA11Y_PDFEVAL='on')
    for d in selected:
        for rep in range(repeats):
            for name in (['current', 'without_llm'] if rep % 2 == 0 else ['without_llm', 'current']):
                dest = out / 'runs' / d['id'] / str(rep) / name
                if (dest / 'result.json').exists():
                    continue
                dest.mkdir(parents=True, exist_ok=True)
                start = time.monotonic()
                rc = invoke([str(Path(sys.executable).with_name('pdfa11y')), 'process', d['path'], '-p', m['arms'][name]['path'],
                             '-o', str(dest), '--no-cache', '--details'], ROOT, env, dest / 'run.log')
                rec = {'document': d['id'], 'repeat': rep, 'arm': name, 'rc': rc,
                       'wall_s': round(time.monotonic() - start, 3), 'manual_review': 'pending'}
                if (dest / 'manifest.json').exists():
                    raw = json.loads((dest / 'manifest.json').read_text())
                    rec.update(status=raw['status'], metrics=raw['metrics'], stages=raw['stages'])
                pdf = dest / 'remediated.pdf'
                if pdf.exists() and d.get('reference'):
                    ref_rc = invoke([str(ROOT / 'pdfeval/.venv/bin/python'), str(BENCH / 'score_reference.py'),
                                     str(pdf), d['reference']], out, env, dest / 'reference.json', 300)
                    rec['reference_rc'] = ref_rc
                    if ref_rc == 0:
                        rec['reference'] = json.loads((dest / 'reference.json').read_text())
                dump(dest / 'result.json', rec)
                print(json.dumps({k: rec[k] for k in ('document', 'repeat', 'arm', 'rc', 'wall_s')}), flush=True)
    return report(out)


def report(out):
    m = check(out)
    rows = [json.loads(p.read_text()) for p in sorted((out / 'runs').glob('*/*/*/result.json'))]
    missing = [{'document': d['id'], 'repeat': r, 'arm': a} for d in m['documents']
               for r in range(m['protocol']['repeats']) for a in m['arms']
               if not any(x['document'] == d['id'] and x['repeat'] == r and x['arm'] == a for x in rows)]
    pairs = []
    for d in m['documents']:
        for rep in range(m['protocol']['repeats']):
            arms = {x['arm']: x for x in rows if x['document'] == d['id'] and x['repeat'] == rep}
            if set(arms) != set(m['arms']):
                continue
            a, b = arms['current'], arms['without_llm']
            def delta(key, section=None):
                av = (a.get(section, {}) if section else a).get(key)
                bv = (b.get(section, {}) if section else b).get(key)
                return round(bv - av, 4) if isinstance(av, (int, float)) and isinstance(bv, (int, float)) else None
            pairs.append({'document': d['id'], 'repeat': rep, 'delta_direction': 'without_llm minus current',
                          'wall_s_delta': delta('wall_s'), 'pipeline_s_delta': delta('run_duration_s', 'metrics'),
                          'heading_f1_delta': delta('heading_f1', 'reference'),
                          'role_f1_delta': delta('role_macro_f1', 'reference'),
                          'order_delta': delta('order', 'reference'),
                          'both_completed': all(x.get('status') in ('succeeded', 'partial') and x['rc'] == 0
                                                for x in (a, b))})
    summary = {'paired_comparisons': pairs, 'recorded_runs': len(rows), 'planned_runs': len(m['documents']) * 6,
               'matrix_complete': not missing, 'missing': missing, 'acceptance': 'pending quality review',
               'runs': rows}
    dump(out / 'summary.json', summary)
    return {k: summary[k] for k in ('recorded_runs', 'planned_runs', 'matrix_complete', 'acceptance')}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action', choices=['prepare', 'check', 'run', 'report'])
    ap.add_argument('out', type=lambda s: Path(s).resolve())
    ap.add_argument('--doc')
    ap.add_argument('--repeats', type=int, choices=[1, 2, 3], default=3)
    a = ap.parse_args()
    if a.action == 'prepare':
        result = prepare(a.out)
    elif a.action == 'check':
        m = check(a.out)
        result = {'valid': True, 'documents': len(m['documents'])}
    elif a.action == 'run':
        result = run(a.out, a.doc, a.repeats)
    else:
        result = report(a.out)
    print(json.dumps(result, ensure_ascii=False, indent=2))
