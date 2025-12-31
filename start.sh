#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ROOT/.env"
  set +a
fi

PROJECT_ROOT_ARG="${1:-}"
if [ -n "$PROJECT_ROOT_ARG" ]; then
  export PROJECT_ROOT="$PROJECT_ROOT_ARG"
  # When explicit project root is passed, derive dependent paths from it.
  unset WORKSPACE_DIR TESTS_DIR DOCS_DIR ARTIFACTS_DIR DOCS_POLICY_PATH LOG_DIR STATE_DB PLAN_PATH TESTS_MANIFEST_PATH
fi

if [ -z "${PROJECT_ROOT:-}" ]; then
  echo "PROJECT_ROOT not set. Run ./init.sh first or pass a path: ./start.sh /path/to/project" >&2
  exit 1
fi

PROJECT_ROOT="${PROJECT_ROOT/#\~/$HOME}"
if [[ "$PROJECT_ROOT" != /* ]]; then
  PROJECT_ROOT="$ROOT/$PROJECT_ROOT"
fi
export PROJECT_ROOT

export ORCHESTRA_ROOT="${ORCHESTRA_ROOT:-$ROOT}"
ORCHESTRA_ROOT="${ORCHESTRA_ROOT/#\~/$HOME}"
export ORCHESTRA_ROOT

export WORKSPACE_DIR="${WORKSPACE_DIR:-$PROJECT_ROOT/src}"
WORKSPACE_DIR="${WORKSPACE_DIR/#\~/$HOME}"
if [[ "$WORKSPACE_DIR" != /* ]]; then
  WORKSPACE_DIR="$PROJECT_ROOT/$WORKSPACE_DIR"
fi
export WORKSPACE_DIR

export TESTS_DIR="${TESTS_DIR:-$PROJECT_ROOT/test}"
TESTS_DIR="${TESTS_DIR/#\~/$HOME}"
if [[ "$TESTS_DIR" != /* ]]; then
  TESTS_DIR="$PROJECT_ROOT/$TESTS_DIR"
fi
export TESTS_DIR

export DOCS_DIR="${DOCS_DIR:-$PROJECT_ROOT/docs}"
DOCS_DIR="${DOCS_DIR/#\~/$HOME}"
if [[ "$DOCS_DIR" != /* ]]; then
  DOCS_DIR="$PROJECT_ROOT/$DOCS_DIR"
fi
export DOCS_DIR

export ARTIFACTS_DIR="${ARTIFACTS_DIR:-$PROJECT_ROOT/.orchestra/artifacts}"
ARTIFACTS_DIR="${ARTIFACTS_DIR/#\~/$HOME}"
if [[ "$ARTIFACTS_DIR" != /* ]]; then
  ARTIFACTS_DIR="$PROJECT_ROOT/$ARTIFACTS_DIR"
fi
export ARTIFACTS_DIR

export DOCS_POLICY_PATH="${DOCS_POLICY_PATH:-$ARTIFACTS_DIR/DOCS_POLICY_ARCHITECT.yaml}"
DOCS_POLICY_PATH="${DOCS_POLICY_PATH/#\~/$HOME}"
if [[ "$DOCS_POLICY_PATH" != /* ]]; then
  DOCS_POLICY_PATH="$PROJECT_ROOT/$DOCS_POLICY_PATH"
fi
export DOCS_POLICY_PATH

export LOG_DIR="${LOG_DIR:-$PROJECT_ROOT/.orchestra/logs}"
LOG_DIR="${LOG_DIR/#\~/$HOME}"
if [[ "$LOG_DIR" != /* ]]; then
  LOG_DIR="$PROJECT_ROOT/$LOG_DIR"
fi
export LOG_DIR

export STATE_DB="${STATE_DB:-$PROJECT_ROOT/.orchestra/state.db}"
STATE_DB="${STATE_DB/#\~/$HOME}"
if [[ "$STATE_DB" != /* ]]; then
  STATE_DB="$PROJECT_ROOT/$STATE_DB"
fi
export STATE_DB

export TESTS_MANIFEST_PATH="${TESTS_MANIFEST_PATH:-$ARTIFACTS_DIR/tests.yaml}"
TESTS_MANIFEST_PATH="${TESTS_MANIFEST_PATH/#\~/$HOME}"
if [[ "$TESTS_MANIFEST_PATH" != /* ]]; then
  TESTS_MANIFEST_PATH="$PROJECT_ROOT/$TESTS_MANIFEST_PATH"
fi
export TESTS_MANIFEST_PATH

if [ -z "${PLAN_PATH:-}" ]; then
  export PLAN_PATH="$ARTIFACTS_DIR/PLAN_STRATEGIST.yaml"
else
  PLAN_PATH="${PLAN_PATH/#\~/$HOME}"
  if [[ "$PLAN_PATH" != /* ]]; then
    PLAN_PATH="$PROJECT_ROOT/$PLAN_PATH"
  fi
  export PLAN_PATH
fi

# OpenCode (headless server)
export OPENCODE_PORT="${OPENCODE_PORT:-4096}"
export OPENCODE_HOST="${OPENCODE_HOST:-127.0.0.1}"
export OPENCODE_BASE_URL="${OPENCODE_BASE_URL:-http://${OPENCODE_HOST}:${OPENCODE_PORT}}"
if [ -z "${OPENCODE_MODEL_POOL:-}" ]; then
  export OPENCODE_MODEL_PROVIDER="${OPENCODE_MODEL_PROVIDER:-zai-coding-plan}"
  export OPENCODE_MODEL_ID="${OPENCODE_MODEL_ID:-glm-4.7}"
fi
export OPENCODE_WAIT_SECONDS="${OPENCODE_WAIT_SECONDS:-120}"
export OPENCODE_TIMEOUT="${OPENCODE_TIMEOUT:-600}"
# Optional: set this to run agents in a different working directory.
export OPENCODE_DIRECTORY="${OPENCODE_DIRECTORY:-$WORKSPACE_DIR}"
OPENCODE_DIRECTORY="${OPENCODE_DIRECTORY/#\~/$HOME}"
export OPENCODE_DIRECTORY

export MAX_CONCURRENCY="${MAX_CONCURRENCY:-2}"
export MAX_PHASE_ATTEMPTS="${MAX_PHASE_ATTEMPTS:-6}"
export NPM_CONFIG_CACHE="${NPM_CONFIG_CACHE:-$ROOT/.npm-cache}"

mkdir -p "$OPENCODE_DIRECTORY" "$ARTIFACTS_DIR" "$LOG_DIR" "$TESTS_DIR" "$DOCS_DIR" "$(dirname "$STATE_DB")"

(cd "$PROJECT_ROOT" && nohup opencode web --hostname "$OPENCODE_HOST" --port "$OPENCODE_PORT" > "$LOG_DIR/opencode.out" 2>&1) &
OPENCODE_PID=$!

# Orchestrator (FastAPI)
nohup "$ROOT/orchestrator/start.sh" > "$LOG_DIR/orchestrator.out" 2>&1 &
ORCH_PID=$!

# Web UI (Vite)
cd "$ROOT/web"
if [ ! -x node_modules/.bin/vite ]; then
  npm install
fi
nohup npm run dev -- --host 127.0.0.1 --port 5173 > "$LOG_DIR/web.out" 2>&1 &
WEB_PID=$!

printf "OpenCode PID: %s\n" "$OPENCODE_PID"
printf "Orchestrator PID: %s\n" "$ORCH_PID"
printf "Web PID: %s\n" "$WEB_PID"
