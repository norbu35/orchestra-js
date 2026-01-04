#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LEGACY_ENV_PATH="$ROOT/.env"
CURRENT_ROOT="$PWD"

if [ -f "$LEGACY_ENV_PATH" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$LEGACY_ENV_PATH"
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

ORCHESTRA_DIR="$PROJECT_ROOT/.orchestra"
CONFIG_FILE="$ORCHESTRA_DIR/config"
ARTIFACTS_DIR="$ORCHESTRA_DIR/artifacts"
WORKTREES_DIR="$ORCHESTRA_DIR/worktrees"
LOGS_DIR="$ORCHESTRA_DIR/logs"

DEFAULT_WORKSPACE_DIR="$PROJECT_ROOT"
DEFAULT_TESTS_DIR="$PROJECT_ROOT/test"
DEFAULT_DOCS_DIR="$PROJECT_ROOT/docs"
DEFAULT_DOCS_POLICY_PATH="$ARTIFACTS_DIR/DOCS_POLICY_ARCHITECT.yaml"
DEFAULT_PLAN_PATH="$ARTIFACTS_DIR/PLAN_STRATEGIST.yaml"
DEFAULT_TESTS_MANIFEST_PATH="$ARTIFACTS_DIR/tests.yaml"
DEFAULT_STATE_DB="$ORCHESTRA_DIR/state.db"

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

OPENCODE_BASE_URL="${OPENCODE_BASE_URL:-http://127.0.0.1:4096}"
OPENCODE_MODEL_PROVIDER="${OPENCODE_MODEL_PROVIDER:-zai-coding-plan}"
OPENCODE_MODEL_ID="${OPENCODE_MODEL_ID:-glm-4.7}"
OPENCODE_MODEL_POOL="${OPENCODE_MODEL_POOL:-zai-coding-plan/glm-4.7,minimax/MiniMax-M2.1,openai/gpt-5.2-pro}"
OPENCODE_WAIT_SECONDS="${OPENCODE_WAIT_SECONDS:-120}"
OPENCODE_TIMEOUT="${OPENCODE_TIMEOUT:-600}"

step_header 3 "Orchestrator Limits"
DEFAULT_MAX_CONCURRENCY="${MAX_CONCURRENCY:-2}"
DEFAULT_MAX_PHASE_ATTEMPTS="${MAX_PHASE_ATTEMPTS:-6}"
DEFAULT_PLAN_REPAIR_MAX_ATTEMPTS="${PLAN_REPAIR_MAX_ATTEMPTS:-2}"
MAX_CONCURRENCY="$(prompt_number "MAX_CONCURRENCY [$DEFAULT_MAX_CONCURRENCY]: " "$DEFAULT_MAX_CONCURRENCY")"
MAX_PHASE_ATTEMPTS="$(prompt_number "MAX_PHASE_ATTEMPTS [$DEFAULT_MAX_PHASE_ATTEMPTS]: " "$DEFAULT_MAX_PHASE_ATTEMPTS")"
PLAN_REPAIR_MAX_ATTEMPTS="$(prompt_number "PLAN_REPAIR_MAX_ATTEMPTS [$DEFAULT_PLAN_REPAIR_MAX_ATTEMPTS]: " "$DEFAULT_PLAN_REPAIR_MAX_ATTEMPTS")"

step_header 4 "Git Repository"
GIT_INIT="skip"
if [ -d "$PROJECT_ROOT/.git" ]; then
  echo "Git repository already exists in $PROJECT_ROOT"
else
  if prompt_yes_no "Initialize git repository? (Y/n): " "Y"; then
    GIT_INIT="init"
  else
    echo "Warning: QA may fail for tasks that require GitHub Actions without a git repository."
  fi
fi

step_header 5 "Review & Apply"
cat <<REVIEW
PROJECT_ROOT:         $PROJECT_ROOT
WORKSPACE_DIR:        $WORKSPACE_DIR
TESTS_DIR:            $TESTS_DIR
DOCS_DIR:             $DOCS_DIR
ARTIFACTS_DIR:        $ARTIFACTS_DIR
WORKTREES_DIR:        $WORKTREES_DIR
STATE_DB:             $DEFAULT_STATE_DB
LOG_DIR:              $LOGS_DIR

MAX_CONCURRENCY:      $MAX_CONCURRENCY
MAX_PHASE_ATTEMPTS:   $MAX_PHASE_ATTEMPTS
PLAN_REPAIR_MAX:      $PLAN_REPAIR_MAX_ATTEMPTS

OPENCODE_BASE_URL:    $OPENCODE_BASE_URL
OPENCODE_MODEL:       $OPENCODE_MODEL_PROVIDER/$OPENCODE_MODEL_ID
OPENCODE_MODEL_POOL:  $OPENCODE_MODEL_POOL
OPENCODE_TIMEOUT:     $OPENCODE_TIMEOUT
OPENCODE_WAIT_SEC:    $OPENCODE_WAIT_SECONDS

Configuration file:   $CONFIG_FILE
REVIEW

if ! prompt_yes_no "Apply these settings? (y/N): " "N"; then
  echo "Cancelled. No changes written."
  exit 1
fi

mkdir -p "$ORCHESTRA_DIR" "$ARTIFACTS_DIR" "$WORKTREES_DIR" "$LOGS_DIR" "$(dirname "$DEFAULT_STATE_DB")"
mkdir -p "$WORKSPACE_DIR" "$TESTS_DIR" "$DOCS_DIR"

cat <<EOF_TOML > "$CONFIG_FILE"
# Orchestra Project Configuration
# Generated by init.sh - DO NOT EDIT MANUALLY
# Run init.sh again to regenerate

[directories]
EOF_TOML

if [ "$WORKSPACE_DIR" != "$PROJECT_ROOT" ]; then
  echo "workspace_dir = \"$WORKSPACE_DIR\"" >> "$CONFIG_FILE"
fi

if [ "$TESTS_DIR" != "$PROJECT_ROOT/test" ]; then
  echo "tests_dir = \"$TESTS_DIR\"" >> "$CONFIG_FILE"
fi

if [ "$DOCS_DIR" != "$PROJECT_ROOT/docs" ]; then
  echo "docs_dir = \"$DOCS_DIR\"" >> "$CONFIG_FILE"
fi

if [ "$ARTIFACTS_DIR" != "$PROJECT_ROOT/.orchestra/artifacts" ]; then
  echo "artifacts_dir = \"$ARTIFACTS_DIR\"" >> "$CONFIG_FILE"
fi

if [ "$WORKTREES_DIR" != "$PROJECT_ROOT/.orchestra/worktrees" ]; then
  echo "worktrees_dir = \"$WORKTREES_DIR\"" >> "$CONFIG_FILE"
fi

if [ "$DEFAULT_STATE_DB" != "$PROJECT_ROOT/.orchestra/state.db" ]; then
  echo "state_db = \"$DEFAULT_STATE_DB\"" >> "$CONFIG_FILE"
fi

if [ "$LOGS_DIR" != "$PROJECT_ROOT/.orchestra/logs" ]; then
  echo "log_dir = \"$LOGS_DIR\"" >> "$CONFIG_FILE"
fi

cat <<EOF_TOML >> "$CONFIG_FILE"

[limits]
max_concurrency = $MAX_CONCURRENCY
max_phase_attempts = $MAX_PHASE_ATTEMPTS
plan_repair_max_attempts = $PLAN_REPAIR_MAX_ATTEMPTS

[opencode]
base_url = "$OPENCODE_BASE_URL"
model_provider = "$OPENCODE_MODEL_PROVIDER"
model_id = "$OPENCODE_MODEL_ID"
model_pool = "$OPENCODE_MODEL_POOL"
wait_seconds = $OPENCODE_WAIT_SECONDS
timeout = $OPENCODE_TIMEOUT

[worktree]
strategy = "per_task"
base_branch = "main"
auto_merge = true
EOF_TOML

echo "Configuration written to $CONFIG_FILE"

if [ ! -f "$DEFAULT_TESTS_MANIFEST_PATH" ]; then
  cat <<'EOF_TESTS' > "$DEFAULT_TESTS_MANIFEST_PATH"
tests:
  unit:
    commands: []
    locations: []
    naming: []
  integration:
    commands: []
    locations: []
    naming: []
  e2e:
    commands: []
    locations: []
    naming: []
EOF_TESTS
  echo "Created default tests manifest at $DEFAULT_TESTS_MANIFEST_PATH"
fi

GIT_IGNORE_PATH="$PROJECT_ROOT/.gitignore"
GIT_IGNORE_TEMPLATE="$ROOT/orchestrator/templates/default.gitignore"

if [ ! -f "$GIT_IGNORE_PATH" ]; then
  if [ -f "$GIT_IGNORE_TEMPLATE" ]; then
    cp "$GIT_IGNORE_TEMPLATE" "$GIT_IGNORE_PATH"
    echo "Added .gitignore from template"
  else
    cat <<'EOF_GITIGNORE' > "$GIT_IGNORE_PATH"
# Orchestra
.orchestra/
*.log

# Environment Variables
.env
.env.local
.env.*.local

# Python
__pycache__/
*.py[cod]
*$py.class
.venv/
venv/
ENV/
env/

# Node
node_modules/
dist/
coverage/
EOF_GITIGNORE
    echo "Added basic .gitignore template (external template not found)"
  fi
fi

if [ "$GIT_INIT" = "init" ]; then
  git -C "$PROJECT_ROOT" init --initial-branch=main >/dev/null 2>&1 || true
  echo "Initialized git repository in $PROJECT_ROOT"
  
  git -C "$PROJECT_ROOT" add .gitignore >/dev/null 2>&1 || true
  if [ -z "$(git -C "$PROJECT_ROOT" log --oneline -1 2>/dev/null)" ]; then
    git -C "$PROJECT_ROOT" commit --allow-empty -m "Initialize workspace" >/dev/null 2>&1 || true
  else
    git -C "$PROJECT_ROOT" commit -m "chore: bootstrap repository" >/dev/null 2>&1 || true
  fi
fi

echo ""
echo "============================================"
echo "  Project initialized successfully!"
echo "============================================"
echo ""
echo "To start the orchestrator:"
echo "  cd $PROJECT_ROOT && /path/to/orchestrator/start.sh"
echo ""
echo "Configuration file: $CONFIG_FILE"
echo ""

if [ "$GIT_INIT" = "init" ]; then
  echo "Git repository initialized."
fi

# Register project in the global registry
if [ -f "$ROOT/orchestrator/project_cli.py" ]; then
  echo "Registering project..."
  # Extract port from OPENCODE_BASE_URL or default to 4096
  OPENCODE_PORT=$(echo "$OPENCODE_BASE_URL" | sed -nE 's/.*:([0-9]+).*/\1/p')
  if [ -z "$OPENCODE_PORT" ]; then
    OPENCODE_PORT=4096
  fi
  
  if python3 "$ROOT/orchestrator/project_cli.py" add "$PROJECT_ROOT" --opencode-port "$OPENCODE_PORT" >/dev/null 2>&1; then
    echo "Project registered successfully."
  else
    echo "Warning: Failed to register project automatically."
  fi
fi

echo "No services were started. Run the orchestrator when ready."
