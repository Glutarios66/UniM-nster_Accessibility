#!/bin/bash
# Isolated environment for the library tests (project dependencies untouched); versions >= 2 weeks old.
cd "$(dirname "$0")/../../.."
export PYTHONPATH=src
exec uv run --no-project --exclude-newer 2026-10-20 --python 3.12 \
  --with pypdf --with pymupdf --with pdfplumber --with pdfminer.six --with pikepdf --with pypdfium2 --with pillow \
  --with numpy --with pydantic --with pyyaml --with langdetect --with lingua-language-detector --with ocrmac \
  --with reportlab --with fonttools "$@"
