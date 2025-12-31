#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -f "$ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ROOT/.env"
  set +a
fi
cd "$ROOT/orchestrator"

REQS_HASH_FILE=".venv/.requirements.sha"

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

REQS_HASH=$(python - <<'PY'
import hashlib
p = "requirements.txt"
with open(p, "rb") as f:
    print(hashlib.sha256(f.read()).hexdigest())
PY
)

NEED_INSTALL=1
if [ -f "$REQS_HASH_FILE" ]; then
  EXISTING=$(cat "$REQS_HASH_FILE")
  if [ "$EXISTING" = "$REQS_HASH" ]; then
    NEED_INSTALL=0
  fi
fi

if [ "$NEED_INSTALL" -eq 1 ]; then
  pip install -q --pre -r requirements.txt
  echo "$REQS_HASH" > "$REQS_HASH_FILE"
fi

export ORCHESTRA_ROOT="${ORCHESTRA_ROOT:-$ROOT}"
ORCHESTRA_ROOT="${ORCHESTRA_ROOT/#\~/$HOME}"
export ORCHESTRA_ROOT

if [ -z "${PROJECT_ROOT:-}" ]; then
  echo "PROJECT_ROOT not set. Run ./start.sh /path/to/project or set PROJECT_ROOT in .env" >&2
  exit 1
fi
PROJECT_ROOT="${PROJECT_ROOT/#\~/$HOME}"
if [[ "$PROJECT_ROOT" != /* ]]; then
  PROJECT_ROOT="$ORCHESTRA_ROOT/$PROJECT_ROOT"
fi
export PROJECT_ROOT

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

if [ -z "${PLAN_PATH:-}" ]; then
  export PLAN_PATH="$ARTIFACTS_DIR/PLAN_STRATEGIST.yaml"
else
  PLAN_PATH="${PLAN_PATH/#\~/$HOME}"
  if [[ "$PLAN_PATH" != /* ]]; then
    PLAN_PATH="$PROJECT_ROOT/$PLAN_PATH"
  fi
  export PLAN_PATH
fi
export OPENCODE_BASE_URL="${OPENCODE_BASE_URL:-http://127.0.0.1:4096}"
export MAX_CONCURRENCY="${MAX_CONCURRENCY:-2}"
export MAX_PHASE_ATTEMPTS="${MAX_PHASE_ATTEMPTS:-3}"
export STATE_DB="${STATE_DB:-$PROJECT_ROOT/.orchestra/state.db}"
STATE_DB="${STATE_DB/#\~/$HOME}"
if [[ "$STATE_DB" != /* ]]; then
  STATE_DB="$PROJECT_ROOT/$STATE_DB"
fi
export STATE_DB
export LOG_DIR="${LOG_DIR:-$PROJECT_ROOT/.orchestra/logs}"
LOG_DIR="${LOG_DIR/#\~/$HOME}"
if [[ "$LOG_DIR" != /* ]]; then
  LOG_DIR="$PROJECT_ROOT/$LOG_DIR"
fi
export LOG_DIR
export OPENCODE_DIRECTORY="${OPENCODE_DIRECTORY:-$WORKSPACE_DIR}"
OPENCODE_DIRECTORY="${OPENCODE_DIRECTORY/#\~/$HOME}"
export OPENCODE_DIRECTORY
export OPENCODE_WAIT_SECONDS="${OPENCODE_WAIT_SECONDS:-120}"
export OPENCODE_TIMEOUT="${OPENCODE_TIMEOUT:-600}"
export PYTHONPATH="${PYTHONPATH:-$ROOT/orchestrator}"
mkdir -p "$ARTIFACTS_DIR" "$LOG_DIR" "$TESTS_DIR" "$DOCS_DIR" "$(dirname "$STATE_DB")"
RELOAD_FLAG=""
if [ "${RELOAD:-0}" = "1" ]; then
  RELOAD_FLAG="--reload"
fi

uvicorn api.app:app --port 8000 $RELOAD_FLAG --app-dir "$ROOT/orchestrator"
