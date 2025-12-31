#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ROOT/.env"
  set +a
fi

kill_port() {
  local port="$1"
  local pids
  pids=$(lsof -nP -iTCP:"$port" -sTCP:LISTEN -t || true)
  if [ -n "$pids" ]; then
    echo "Killing processes on port $port: $pids"
    kill $pids || true
  else
    echo "No process listening on port $port"
  fi
}

OPENCODE_PORT="${OPENCODE_PORT:-4096}"
ORCHESTRATOR_PORT="${ORCHESTRATOR_PORT:-8000}"
WEB_PORT="${WEB_PORT:-5173}"

kill_port "$OPENCODE_PORT"
kill_port "$ORCHESTRATOR_PORT"
kill_port "$WEB_PORT"
