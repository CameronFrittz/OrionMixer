#!/usr/bin/env bash
# One-shot dev setup (Linux/macOS, and Claude Code cloud sessions).
set -euo pipefail
cd "$(dirname "$0")/.."

git submodule update --init --recursive

python3 -m venv backend/.venv
backend/.venv/bin/pip install -q -r backend/requirements-dev.txt

(cd app && npm ci --no-audit --no-fund)

echo "Ready. Tests: (cd backend && .venv/bin/python -m pytest -q tests)"
