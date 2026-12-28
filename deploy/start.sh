#!/bin/sh
set -eu
mkdir -p "$VERIFORGE_WORKSPACE"
run() { name=$1; port=$2; PYTHONPATH=/app/shared:/app/services/$name uvicorn app.main:app --app-dir /app/services/$name --host 127.0.0.1 --port $port & }
run agent 8001
run indexing 8002
run verification 8003
run evaluation 8004
trap 'kill $(jobs -p) 2>/dev/null || true' INT TERM EXIT
PYTHONPATH=/app/shared:/app/services/api exec uvicorn app.main:app --app-dir /app/services/api --host 0.0.0.0 --port ${PORT:-8000}
