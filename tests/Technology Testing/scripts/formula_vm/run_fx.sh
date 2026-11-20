#!/bin/bash
# runs as pdfa11y; reuses its uv cache; models in /tmp/fxbench/models (existing ones symlinked)
cd /tmp/fxbench
export PADDLE_PDX_CACHE_HOME=/tmp/fxbench/models HOME=/var/lib/pdfa11y/home
CMD="uv run --no-project --python 3.12 --exclude-newer 2026-10-23 --with paddleocr[doc-parser]==3.7.0 --with paddlepaddle==3.3.1 --with pypdfium2 python"
one() { s=$(date +%s.%N); o=$($CMD fx_engine.py "$@" 2>/tmp/fxbench/err.txt | tail -1); e=$(date +%s.%N); echo "{\"args\":\"$*\",\"wall\":$(echo "$e - $s" | bc),\"out\":${o:-null},\"err\":$(tail -c 300 /tmp/fxbench/err.txt | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))')}" >> results.jsonl; echo "$* done"; }
for m in PP-DocLayout_plus-L PP-DocLayout-L PP-DocLayout-M PP-DocLayout-S; do one layout $m GPT.pdf 1,4,5; done
one layout PP-DocLayout_plus-L GPT.pdf 1,4,5 mkldnn
for m in PP-FormulaNet_plus-M PP-FormulaNet_plus-S PP-FormulaNet-S; do one formula $m GPT.pdf boxes.json; done
one formula PP-FormulaNet_plus-M GPT.pdf boxes.json nomkldnn
echo FX_DONE
