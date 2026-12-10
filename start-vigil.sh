#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

echo "================================"
echo "       VIGIL SERVER"
echo "================================"

if curl -fsS http://localhost:8000/health >/dev/null 2>&1; then
    echo "VIGIL API is already running on port 8000."
    exit 0
fi

echo "Starting VIGIL API..."

python -m uvicorn backend.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --reload
