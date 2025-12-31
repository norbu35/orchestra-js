#!/usr/bin/env bash
set -euo pipefail

PID=$(lsof -nP -iTCP:8000 -sTCP:LISTEN -t || true)
if [ -z "$PID" ]; then
  echo "No orchestrator process on port 8000"
  exit 0
fi

echo "Killing orchestrator PID $PID"
kill $PID || true
