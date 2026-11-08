#!/bin/bash
# Bring the current code to the server and restart the API.
#   deploy/server/update.sh            (from the project folder on the Mac)
# Only code is transferred: never .env, var/, out/, Test Files/, Test PDFs/, pdfeval/ or technology-test data.
set -euo pipefail
HOST="${PDFA11Y_SERVER:-root@82.165.179.189}"
cd "$(dirname "$0")/../.."
rsync -az --delete \
  --exclude='.venv/' --exclude='var/' --exclude='out/' --exclude='Test Files/' --exclude='Test PDFs/' --exclude='.env' \
  --exclude='pdfeval/' --exclude='examples/' --exclude='tests/Technology Testing/' --exclude='fixtures/external/' \
  --exclude='__pycache__/' --exclude='.pytest_cache/' --exclude='*.egg-info/' --exclude='.DS_Store' \
  ./ "$HOST:/opt/pdfa11y/app/"
ssh "$HOST" 'set -e
  chown -R pdfa11y:pdfa11y /opt/pdfa11y/app
  cd /opt/pdfa11y/app
  runuser -u pdfa11y -- env HOME=/opt/pdfa11y uv sync --frozen --quiet
  systemctl restart pdfa11y-api
  sleep 4
  systemctl is-active pdfa11y-api
  curl -s http://127.0.0.1:8000/health; echo'
