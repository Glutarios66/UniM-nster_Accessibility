#!/bin/bash
# Bring the current code to the server and restart the API.
#   deploy/server/update.sh                         (from the project folder on the Mac; default host pdfa11y-uni)
#   PDFA11Y_SERVER=root@82.165.179.189 deploy/server/update.sh      (old 1&1 server)
#
# Allowlist: only the files the server needs are transferred (src/, pyproject.toml, uv.lock, .python-version,
# README.md, deploy/, fixtures/ without external/). Never .env, .git, var/, out/, experiments/, Test Files/,
# Test PDFs/, pdfeval/ or technology-test data. A non-root SSH user works through passwordless sudo.
set -euo pipefail
HOST="${PDFA11Y_SERVER:-pdfa11y-uni}"
cd "$(dirname "$0")/../.."
for f in src pyproject.toml uv.lock .python-version README.md deploy fixtures; do
  [ -e "$f" ] || { echo "missing $f" >&2; exit 1; }
done
rsync -az --delete --rsync-path="sudo rsync" \
  --exclude='__pycache__/' --exclude='*.egg-info/' --exclude='.DS_Store' --exclude='fixtures/external/' \
  --exclude='.env' --exclude='.env.*' \
  src pyproject.toml uv.lock .python-version README.md deploy fixtures \
  "$HOST:/opt/pdfa11y/app/"
ssh "$HOST" 'sudo bash -s' <<'EOF'
set -e
chown -R pdfa11y:pdfa11y /opt/pdfa11y/app
cd /opt/pdfa11y/app
runuser -u pdfa11y -- env HOME=/opt/pdfa11y uv sync --frozen --no-dev --quiet
systemctl restart pdfa11y-api
sleep 5
systemctl is-active pdfa11y-api
curl -s http://127.0.0.1:8000/health; echo
EOF
