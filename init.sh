#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_PATH="$ROOT/.env"
CURRENT_ROOT="$PWD"

if [ -f "$CONFIG_PATH" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$CONFIG_PATH"
  set +a
fi

STEP_TOTAL=5

step_header() {
  local step="$1"
  local title="$2"
  printf "\nStep %s/%s: %s\n" "$step" "$STEP_TOTAL" "$title"
  printf "%s\n" "------------------------------------------------------------"
}

normalize_path() {
  local base="$1"
  local input="$2"
  local path="$input"
  path="${path/#\~/$HOME}"
  if [[ "$path" != /* ]]; then
    path="$base/$path"
  fi
  printf "%s" "$path"
}

prompt_yes_no() {
  local prompt="$1"
  local default="$2"
  local reply
  while true; do
    read -r -p "$prompt" reply
    if [ -z "$reply" ]; then
      reply="$default"
    fi
    case "$reply" in
      y|Y|yes|YES) return 0 ;;
      n|N|no|NO) return 1 ;;
      *) echo "Please answer y or n." ;;
    esac
  done
}

prompt_number() {
  local prompt="$1"
  local default="$2"
  local value
  while true; do
    read -r -p "$prompt" value
    if [ -z "$value" ]; then
      value="$default"
    fi
    if [[ "$value" =~ ^[0-9]+$ ]] && [ "$value" -gt 0 ]; then
      printf "%s" "$value"
      return
    fi
    echo "Please enter a positive integer."
  done
}

step_header 1 "Project Root"
echo "Leave empty to use the current directory: $CURRENT_ROOT"
PROJECT_ROOT=""
while true; do
  read -r -p "PROJECT_ROOT: " input_root
  if [ -z "$input_root" ]; then
    PROJECT_ROOT="$CURRENT_ROOT"
    echo "Using existing directory: $PROJECT_ROOT"
    break
  fi
  PROJECT_ROOT="$(normalize_path "$CURRENT_ROOT" "$input_root")"
  if [ -e "$PROJECT_ROOT" ]; then
    echo "Path already exists: $PROJECT_ROOT"
    echo "Choose a new folder or leave empty to use the current directory."
    continue
  fi
  mkdir -p "$PROJECT_ROOT"
  echo "Created directory: $PROJECT_ROOT"
  break
done

DEFAULT_WORKSPACE_DIR="$PROJECT_ROOT/src"
DEFAULT_TESTS_DIR="$PROJECT_ROOT/test"
DEFAULT_DOCS_DIR="$PROJECT_ROOT/docs"
DEFAULT_ARTIFACTS_DIR="$PROJECT_ROOT/.orchestra/artifacts"
DEFAULT_DOCS_POLICY_PATH="$DEFAULT_ARTIFACTS_DIR/DOCS_POLICY_ARCHITECT.yaml"
DEFAULT_PLAN_PATH="$DEFAULT_ARTIFACTS_DIR/PLAN_STRATEGIST.yaml"
DEFAULT_TESTS_MANIFEST_PATH="$DEFAULT_ARTIFACTS_DIR/tests.yaml"
DEFAULT_LOG_DIR="$PROJECT_ROOT/.orchestra/logs"
DEFAULT_STATE_DB="$PROJECT_ROOT/.orchestra/state.db"

step_header 2 "Directory Layout"
echo "Default paths are derived from PROJECT_ROOT."
if prompt_yes_no "Use default WORKSPACE/TESTS/DOCS directories? (Y/n): " "Y"; then
  WORKSPACE_DIR="$DEFAULT_WORKSPACE_DIR"
  TESTS_DIR="$DEFAULT_TESTS_DIR"
  DOCS_DIR="$DEFAULT_DOCS_DIR"
else
  read -r -p "WORKSPACE_DIR [$DEFAULT_WORKSPACE_DIR]: " input_workspace
  if [ -z "$input_workspace" ]; then
    WORKSPACE_DIR="$DEFAULT_WORKSPACE_DIR"
  else
    WORKSPACE_DIR="$(normalize_path "$PROJECT_ROOT" "$input_workspace")"
  fi

  read -r -p "TESTS_DIR [$DEFAULT_TESTS_DIR]: " input_tests
  if [ -z "$input_tests" ]; then
    TESTS_DIR="$DEFAULT_TESTS_DIR"
  else
    TESTS_DIR="$(normalize_path "$PROJECT_ROOT" "$input_tests")"
  fi

  read -r -p "DOCS_DIR [$DEFAULT_DOCS_DIR]: " input_docs
  if [ -z "$input_docs" ]; then
    DOCS_DIR="$DEFAULT_DOCS_DIR"
  else
    DOCS_DIR="$(normalize_path "$PROJECT_ROOT" "$input_docs")"
  fi
fi

ARTIFACTS_DIR="$DEFAULT_ARTIFACTS_DIR"
DOCS_POLICY_PATH="$DEFAULT_DOCS_POLICY_PATH"
PLAN_PATH="$DEFAULT_PLAN_PATH"
TESTS_MANIFEST_PATH="$DEFAULT_TESTS_MANIFEST_PATH"
LOG_DIR="$DEFAULT_LOG_DIR"
STATE_DB="$DEFAULT_STATE_DB"
OPENCODE_DIRECTORY="$WORKSPACE_DIR"

step_header 3 "Orchestrator Limits"
DEFAULT_MAX_CONCURRENCY="${MAX_CONCURRENCY:-2}"
DEFAULT_MAX_PHASE_ATTEMPTS="${MAX_PHASE_ATTEMPTS:-6}"
MAX_CONCURRENCY="$(prompt_number "MAX_CONCURRENCY [$DEFAULT_MAX_CONCURRENCY]: " "$DEFAULT_MAX_CONCURRENCY")"
MAX_PHASE_ATTEMPTS="$(prompt_number "MAX_PHASE_ATTEMPTS [$DEFAULT_MAX_PHASE_ATTEMPTS]: " "$DEFAULT_MAX_PHASE_ATTEMPTS")"

step_header 4 "Git Repository"
GIT_INIT="skip"
if [ -d "$PROJECT_ROOT/.git" ]; then
  echo "Git repository already exists in $PROJECT_ROOT"
else
  if prompt_yes_no "Initialize git repository? (y/N): " "N"; then
    GIT_INIT="init"
  else
    echo "Warning: QA may fail for tasks that require GitHub Actions without a git repository."
  fi
fi

step_header 5 "Review & Apply"
cat <<REVIEW
PROJECT_ROOT:        $PROJECT_ROOT
WORKSPACE_DIR:       $WORKSPACE_DIR
TESTS_DIR:           $TESTS_DIR
DOCS_DIR:            $DOCS_DIR
ARTIFACTS_DIR:       $ARTIFACTS_DIR
DOCS_POLICY_PATH:    $DOCS_POLICY_PATH
PLAN_PATH:           $PLAN_PATH
TESTS_MANIFEST_PATH: $TESTS_MANIFEST_PATH
LOG_DIR:             $LOG_DIR
STATE_DB:            $STATE_DB

MAX_CONCURRENCY:     $MAX_CONCURRENCY
MAX_PHASE_ATTEMPTS:  $MAX_PHASE_ATTEMPTS

OPENCODE_BASE_URL:   ${OPENCODE_BASE_URL:-http://127.0.0.1:4096}
OPENCODE_MODEL:      ${OPENCODE_MODEL_PROVIDER:-zai-coding-plan}/${OPENCODE_MODEL_ID:-glm-4.7}
OPENCODE_MODEL_POOL: ${OPENCODE_MODEL_POOL:-}
OPENCODE_DIRECTORY:  $OPENCODE_DIRECTORY
OPENCODE_TIMEOUT:    ${OPENCODE_TIMEOUT:-600}
OPENCODE_WAIT_SEC:   ${OPENCODE_WAIT_SECONDS:-120}
REVIEW

if ! prompt_yes_no "Apply these settings? (y/N): " "N"; then
  echo "Cancelled. No changes written."
  exit 1
fi

cat <<EOF_CFG > "$CONFIG_PATH"
# Orchestra TUI config (generated)
PROJECT_ROOT="$PROJECT_ROOT"
WORKSPACE_DIR="$WORKSPACE_DIR"
TESTS_DIR="$TESTS_DIR"
DOCS_DIR="$DOCS_DIR"
ARTIFACTS_DIR="$ARTIFACTS_DIR"
DOCS_POLICY_PATH="$DOCS_POLICY_PATH"
PLAN_PATH="$PLAN_PATH"
TESTS_MANIFEST_PATH="$TESTS_MANIFEST_PATH"
LOG_DIR="$LOG_DIR"
STATE_DB="$STATE_DB"

OPENCODE_HOST=${OPENCODE_HOST:-127.0.0.1}
OPENCODE_PORT=${OPENCODE_PORT:-4096}
OPENCODE_BASE_URL="${OPENCODE_BASE_URL:-http://127.0.0.1:4096}"
OPENCODE_MODEL_PROVIDER="${OPENCODE_MODEL_PROVIDER:-zai-coding-plan}"
OPENCODE_MODEL_ID="${OPENCODE_MODEL_ID:-glm-4.7}"
OPENCODE_MODEL_POOL="${OPENCODE_MODEL_POOL:-zai-coding-plan/glm-4.7,minimax/MiniMax-M2.1,openai/gpt-5.2-pro}"
OPENCODE_WAIT_SECONDS=${OPENCODE_WAIT_SECONDS:-120}
OPENCODE_TIMEOUT=${OPENCODE_TIMEOUT:-600}
OPENCODE_DIRECTORY="$OPENCODE_DIRECTORY"

MAX_CONCURRENCY=$MAX_CONCURRENCY
MAX_PHASE_ATTEMPTS=$MAX_PHASE_ATTEMPTS
RELOAD=${RELOAD:-0}
WORKTREE_STRATEGY=${WORKTREE_STRATEGY:-disabled}
EOF_CFG

if [ "$GIT_INIT" = "init" ]; then
  git -C "$PROJECT_ROOT" init --initial-branch=main >/dev/null 2>&1 || true
  echo "Initialized git repository in $PROJECT_ROOT"
  GIT_IGNORE_PATH="$PROJECT_ROOT/.gitignore"
  if [ ! -f "$GIT_IGNORE_PATH" ]; then
    cat <<'EOF_GITIGNORE' > "$GIT_IGNORE_PATH"
.orchestra/
dist/
node_modules/
__pycache__/
*.log
*.pyc
EOF_GITIGNORE
    echo "Added .gitignore template"
  fi
  git -C "$PROJECT_ROOT" add .gitignore >/dev/null 2>&1 || true
  if [ -z "$(git -C "$PROJECT_ROOT" log --oneline -1 2>/dev/null)" ]; then
    git -C "$PROJECT_ROOT" commit --allow-empty -m "Initialize workspace" >/dev/null 2>&1 || true
  else
    git -C "$PROJECT_ROOT" commit -m "chore: bootstrap repository" >/dev/null 2>&1 || true
  fi
fi

echo "Configuration written to $CONFIG_PATH"
echo "No services were started. Run the orchestrator and UI when ready."
