#!/usr/bin/env bash
# Single-service build: install the API, then build the SPA that Django serves.
set -euo pipefail
cd "$(dirname "$0")"

python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt

cd frontend
npm ci --no-audit --no-fund
npm run build
