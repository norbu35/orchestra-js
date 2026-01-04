#!/usr/bin/env bash
set -euo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly ORCHESTRA_ROOT="$(cd "$SCRIPT_DIR" && pwd)"
readonly PORT=8000
DEFAULT_OPENCODE_PORT=4096

ANSI_RED='\033[0;31m'
ANSI_GREEN='\033[0;32m'
ANSI_YELLOW='\033[1;33m'
ANSI_BLUE='\033[0;34m'
ANSI_RESET='\033[0m'

log() {
    local msg="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
    echo -e "${ANSI_BLUE}[START]${ANSI_RESET} $msg"
}

info() {
    echo -e "${ANSI_BLUE}[INFO]${ANSI_RESET} $*"
}

success() {
    echo -e "${ANSI_GREEN}[OK]${ANSI_RESET} $*" | tee -a "$LOG_FILE"
}

warn() {
    echo -e "${ANSI_YELLOW}[WARN]${ANSI_RESET} $*" | tee -a "$LOG_FILE"
    echo -e "${ANSI_YELLOW}[WARN]${ANSI_RESET} $*" >&2
}

error() {
    echo -e "${ANSI_RED}[ERROR]${ANSI_RESET} $*" | tee -a "$LOG_FILE"
    echo -e "${ANSI_RED}[ERROR]${ANSI_RESET} $*" >&2
}

fail() {
    error "$@"
    cleanup_pid
    exit 1
}

cleanup_pid() {
    if [ -n "$PID_FILE" ] && [ -f "$PID_FILE" ]; then
        rm -f "$PID_FILE" 2>/dev/null || true
    fi
}

check_dependency() {
    local cmd=$1
    if ! command -v "$cmd" >/dev/null 2>&1; then
        fail "Required dependency '$cmd' is not installed"
    fi
}

check_port() {
    local port=$1
    if lsof -nP -iTCP:$port -sTCP:LISTEN -t >/dev/null 2>&1; then
        return 0
    fi
    return 1
}

get_pid_by_port() {
    local port=$1
    lsof -nP -iTCP:$port -sTCP:LISTEN -t 2>/dev/null || true
}

stop_existing() {
    local pid
    pid=$(get_pid_by_port $PORT)
    if [ -n "$pid" ]; then
        log "Found existing orchestrator on port $PORT (PID: $pid)"
        log "Stopping existing process..."

        kill -TERM "$pid" 2>/dev/null || true

        local count=0
        while kill -0 "$pid" 2>/dev/null && [ $count -lt 30 ]; do
            sleep 1
            ((count++))
        done

        if kill -0 "$pid" 2>/dev/null; then
            warn "Process still running after 30s, sending SIGKILL..."
            kill -9 "$pid" 2>/dev/null || true
            sleep 1
        fi

        if kill -0 "$pid" 2>/dev/null; then
            fail "Failed to stop existing process $pid"
        fi

        success "Existing process stopped"
    fi
}

check_opencode() {
    local opencode_port="${OPENCODE_PORT:-$DEFAULT_OPENCODE_PORT}"
    local opencode_url="${OPENCODE_BASE_URL:-http://127.0.0.1:$opencode_port}"
    info "Checking OpenCode availability at $opencode_url..."

    check_dependency curl

    local max_attempts=5
    local attempt=1
    local response_code

    while [ $attempt -le $max_attempts ]; do
        response_code=$(curl -sf -o /dev/null -w "%{http_code}" "${opencode_url}/health" 2>/dev/null || echo "000")

        if [ "$response_code" = "200" ]; then
            success "OpenCode is healthy (HTTP $response_code)"
            return 0
        fi

        warn "OpenCode not ready (HTTP $response_code, attempt $attempt/$max_attempts)"
        sleep 2
        ((attempt++))
    done

    error "OpenCode failed to respond after $max_attempts attempts"
    echo ""
    echo "To start OpenCode, run:"
    echo "  opencode serve"
    echo ""
    echo "Or manually start the OpenCode server on port ${OPENCODE_PORT:-$DEFAULT_OPENCODE_PORT}"
    echo ""

    read -p "Continue anyway? (y/N) " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        fail "Aborted by user"
    fi
}

validate_git() {
    log "Validating git configuration..."

    check_dependency git

    if [ ! -d "$PROJECT_ROOT/.git" ]; then
        warn "Project is not a git repository: $PROJECT_ROOT"
        warn "Worktree feature will be disabled"
        export WORKTREE_STRATEGY="disabled"
        return 0
    fi

    log "  Git repository: $PROJECT_ROOT"

    local branch
    branch=$(git -C "$PROJECT_ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")

    if [ -z "$branch" ]; then
        error "Cannot determine current branch"
        warn "Worktree feature may not work correctly"
    else
        log "  Current branch: $branch"
    fi

    if [ -z "$(git -C "$PROJECT_ROOT" log --oneline -1 2>/dev/null || true)" ]; then
        error "Repository has no commits"
        error "Worktree creation will fail without initial commit"

        if [ "${WORKTREE_STRATEGY:-per_task}" != "disabled" ]; then
            read -p "Create initial empty commit? (Y/n) " -n 1 -r
            echo
            if [[ ! $REPLY =~ ^[Nn]$ ]]; then
                log "Creating initial commit..."
                git -C "$PROJECT_ROOT" commit --allow-empty -m "Initialize repository" 2>/dev/null || {
                    fail "Failed to create initial commit"
                }
                success "Initial commit created"
            else
                warn "Continuing without commits - worktrees may fail"
            fi
        fi
    fi

    if [ -n "${WORKTREE_BASE_BRANCH:-}" ]; then
        if ! git -C "$PROJECT_ROOT" rev-parse --verify "${WORKTREE_BASE_BRANCH}" >/dev/null 2>&1; then
            warn "Base branch '${WORKTREE_BASE_BRANCH}' does not exist, using current branch"
            export WORKTREE_BASE_BRANCH="$branch"
        fi
    fi

    success "Git validation passed"
}

validate_project() {
    log "Validating project configuration..."

    if [ ! -f "$PLAN_PATH" ]; then
        fail "Plan file not found: $PLAN_PATH"
    fi
    log "  Plan file: $PLAN_PATH"

    if [ ! -f "$TESTS_MANIFEST_PATH" ]; then
        warn "Tests manifest not found: $TESTS_MANIFEST_PATH"
        mkdir -p "$(dirname "$TESTS_MANIFEST_PATH")"
        cat <<'EOF_TESTS' > "$TESTS_MANIFEST_PATH"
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
        log "  Created default tests manifest at $TESTS_MANIFEST_PATH"
    fi
    log "  Tests manifest: $TESTS_MANIFEST_PATH"

    if [ ! -d "$WORKSPACE_DIR" ]; then
        warn "Workspace directory does not exist: $WORKSPACE_DIR"
        log "  Will be created when tasks run"
    fi

    if [ ! -d "$TESTS_DIR" ]; then
        warn "Tests directory does not exist: $TESTS_DIR"
        log "  Will be created when tasks run"
    fi

    if [ ! -d "$DOCS_DIR" ]; then
        warn "Docs directory does not exist: $DOCS_DIR"
        log "  Will be created when tasks run"
    fi

    success "Project validation passed"
}

setup_virtualenv() {
    log "Setting up Python virtual environment..."

    local python_bin="python3"
    if command -v python3 >/dev/null 2>&1; then
        local python3_too_new
        python3_too_new=$(python3 - <<'PY'
import sys
print("1" if sys.version_info >= (3, 14) else "0")
PY
        )
        if [ "$python3_too_new" = "1" ]; then
            if command -v python3.12 >/dev/null 2>&1; then
                python_bin="python3.12"
            elif command -v python3.13 >/dev/null 2>&1; then
                python_bin="python3.13"
            fi
        fi
    fi

    check_dependency "$python_bin"

    if [ ! -d "$SCRIPT_DIR/.venv" ]; then
        info "Creating new virtual environment..."
        "$python_bin" -m venv "$SCRIPT_DIR/.venv"
    else
        log "Using existing virtual environment"
    fi

    source "$SCRIPT_DIR/.venv/bin/activate"

    local python_version
    python_version=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>/dev/null || echo "unknown")
    log "  Python version: $python_version"

    local REQS_HASH_FILE="$SCRIPT_DIR/.venv/.requirements.sha"
    local REQS_HASH

    REQS_HASH=$(python3 - <<PY
import hashlib
import os
req_file = "$SCRIPT_DIR/requirements.txt"
with open(req_file, "rb") as f:
    print(hashlib.sha256(f.read()).hexdigest())
PY
)

    local NEED_INSTALL=1
    if [ -f "$REQS_HASH_FILE" ]; then
        local EXISTING
        EXISTING=$(cat "$REQS_HASH_FILE" 2>/dev/null || true)
        if [ "$EXISTING" = "$REQS_HASH" ]; then
            NEED_INSTALL=0
        fi
    fi

    if [ "$NEED_INSTALL" -eq 1 ]; then
        log "Dependencies changed, reinstalling..."
        if ! pip install --quiet -r "$SCRIPT_DIR/requirements.txt" 2>&1 | grep -v "already satisfied" | grep -v "Requirement already satisfied" || true; then
            warn "Some pip installations had warnings (continuing anyway)"
        fi
        echo "$REQS_HASH" > "$REQS_HASH_FILE"
        success "Dependencies installed"
    else
        log "Dependencies up to date"
    fi
}

setup_directories() {
    log "Creating required directories..."
    local artifacts_dir="${ARTIFACTS_DIR:-$PROJECT_ROOT/.orchestra/artifacts}"
    local tests_dir="${TESTS_DIR:-$PROJECT_ROOT/test}"
    local docs_dir="${DOCS_DIR:-$PROJECT_ROOT/docs}"
    local workspace_dir="${WORKSPACE_DIR:-$PROJECT_ROOT/src}"
    local state_db_dir
    state_db_dir="$(dirname "${STATE_DB:-$PROJECT_ROOT/.orchestra/state.db}")"
    mkdir -p "$artifacts_dir" "$LOG_DIR" "$tests_dir" "$docs_dir" "$workspace_dir" "$state_db_dir" "$(dirname "$LOG_FILE")"
    success "Directories ready"
}

load_project_config() {
    local config_path="$PROJECT_ROOT/.orchestra/config"
    local legacy_path="$PROJECT_ROOT/.env"

    if [ -f "$config_path" ]; then
        info "Loading project config from $config_path"

        if command -v python3 >/dev/null 2>&1; then
            eval "$(python3 - "$config_path" << 'PYTHON_SCRIPT'
import sys
import os
import shlex

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None

config_path = sys.argv[1]

def env_key(section: str, key: str) -> str:
    section_key = (section or "").strip().lower()
    nested_key = (key or "").strip().lower()

    if section_key == "directories":
        mapping = {
            "workspace_dir": "WORKSPACE_DIR",
            "tests_dir": "TESTS_DIR",
            "docs_dir": "DOCS_DIR",
            "artifacts_dir": "ARTIFACTS_DIR",
            "worktrees_dir": "WORKTREE_ROOT",
            "state_db": "STATE_DB",
            "log_dir": "LOG_DIR",
        }
        return mapping.get(nested_key, key.upper().replace("-", "_"))

    if section_key == "limits":
        mapping = {
            "max_concurrency": "MAX_CONCURRENCY",
            "max_phase_attempts": "MAX_PHASE_ATTEMPTS",
            "plan_repair_max_attempts": "PLAN_REPAIR_MAX_ATTEMPTS",
        }
        return mapping.get(nested_key, key.upper().replace("-", "_"))

    if section_key == "opencode":
        mapping = {
            "base_url": "OPENCODE_BASE_URL",
            "model_provider": "OPENCODE_MODEL_PROVIDER",
            "model_id": "OPENCODE_MODEL_ID",
            "model_pool": "OPENCODE_MODEL_POOL",
            "wait_seconds": "OPENCODE_WAIT_SECONDS",
            "timeout": "OPENCODE_TIMEOUT",
            "plan_repair_model": "PLAN_REPAIR_MODEL",
        }
        return mapping.get(nested_key, f"OPENCODE_{key}".upper().replace("-", "_"))

    if section_key == "worktree":
        mapping = {
            "strategy": "WORKTREE_STRATEGY",
            "base_branch": "WORKTREE_BASE_BRANCH",
            "auto_merge": "WORKTREE_AUTO_MERGE",
        }
        return mapping.get(nested_key, f"WORKTREE_{key}".upper().replace("-", "_"))

    return key.upper().replace("-", "_")

def emit_export(key: str, value) -> None:
    if os.environ.get(key):
        return
    if key == "OPENCODE_BASE_URL" and os.environ.get("OPENCODE_PORT"):
        return
    if value is None:
        return
    if isinstance(value, bool):
        value = "true" if value else "false"
    elif isinstance(value, int):
        value = str(value)
    elif not isinstance(value, str):
        value = str(value)
    print(f"export {key}={shlex.quote(value)}")

try:
    with open(config_path, "rb") as f:
        if tomllib:
            config = tomllib.load(f)
        else:
            import json
            import tomllib
            with open(config_path, "r") as rf:
                content = rf.read()
            config = tomllib.loads(content)

    for section, values in config.items():
        if not isinstance(values, dict):
            continue
        for key, value in values.items():
            emit_export(env_key(section, str(key)), value)

except Exception as e:
    print(f"Warning: Failed to parse config: {e}", file=sys.stderr)
PYTHON_SCRIPT
)"
            return 0
        else
            warn "Python not available, skipping config loading"
            return 1
        fi
    fi

    if [ -f "$legacy_path" ]; then
        info "Loading project config from legacy .env"
        set -a
        . "$legacy_path"
        set +a
        return 0
    fi

    warn "No project config found at $PROJECT_ROOT/.orchestra/config or $PROJECT_ROOT/.env"
    return 1
}

resolve_project_root() {
    local project_root="${1:-}"

    if [ -n "$project_root" ]; then
        echo "$project_root"
        return 0
    fi

    if [ -n "${PROJECT_ROOT:-}" ]; then
        echo "$PROJECT_ROOT"
        return 0
    fi

    local search_root="$PWD"
    while [ "$search_root" != "/" ] && [ "$search_root" != "" ]; do
        if [ -f "$search_root/.orchestra/config" ] || [ -f "$search_root/.env" ]; then
            echo "$search_root"
            return 0
        fi
        search_root=$(dirname "$search_root")
    done

    return 1
}

start_server() {
    log "Starting Orchestra orchestrator..."
    echo ""
    log "Host:   0.0.0.0"
    log "Port:   $PORT"
    log "Web UI: http://localhost:$PORT"
    log "Docs:   http://localhost:$PORT/docs"
    echo ""

    export ORCHESTRA_ROOT
    export PROJECT_ROOT

    info "Managing project at: $PROJECT_ROOT"
    info "Logs directory: $LOG_DIR"

    export WORKSPACE_DIR="${WORKSPACE_DIR:-$PROJECT_ROOT}"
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

    export PLAN_PATH="${PLAN_PATH:-$ARTIFACTS_DIR/PLAN_STRATEGIST.yaml}"
    PLAN_PATH="${PLAN_PATH/#\~/$HOME}"
    if [[ "$PLAN_PATH" != /* ]]; then
        PLAN_PATH="$PROJECT_ROOT/$PLAN_PATH"
    fi
    export PLAN_PATH

    export OPENCODE_BASE_URL="${OPENCODE_BASE_URL:-http://127.0.0.1:${OPENCODE_PORT:-$DEFAULT_OPENCODE_PORT}}"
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
    export WORKTREE_STRATEGY="${WORKTREE_STRATEGY:-per_task}"
    export WORKTREE_ROOT="${WORKTREE_ROOT:-$PROJECT_ROOT/.orchestra/worktrees}"
    export WORKTREE_BASE_BRANCH="${WORKTREE_BASE_BRANCH:-main}"
    export WORKTREE_AUTO_MERGE="${WORKTREE_AUTO_MERGE:-true}"

    log "Worktree strategy: $WORKTREE_STRATEGY"
    if [ "$WORKTREE_STRATEGY" = "per_task" ]; then
        log "  Base branch: $WORKTREE_BASE_BRANCH"
        log "  Worktree root: $WORKTREE_ROOT"
    fi

    cd "$SCRIPT_DIR"

    trap 'log "Received shutdown signal"; stop_existing; cleanup_pid; exit 0' SIGINT SIGTERM

    local reload_flag=""
    if [ "${RELOAD:-0}" = "1" ]; then
        reload_flag="--reload"
        info "Reload mode enabled (auto-reload on code changes)"
    fi

    export PYTHONPATH="${PYTHONPATH:-${SCRIPT_DIR}}"
    uvicorn api.app:app --host 0.0.0.0 --port $PORT $reload_flag 2>&1 | \
        tee -a "$LOG_FILE" &
    local SERVER_PID=$!

    echo "$SERVER_PID" > "$PID_FILE"

    sleep 3

    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        fail "Server failed to start. Check logs at $LOG_FILE"
    fi

    success "Orchestrator started (PID: $SERVER_PID)"
    echo ""
    echo "============================================"
    echo "  Orchestrator is running!"
    echo "============================================"
    echo ""
    echo "  Project:     $PROJECT_ROOT"
    echo "  Web UI:      http://localhost:$PORT"
    echo "  API Docs:    http://localhost:$PORT/docs"
    echo "  Logs:        $LOG_FILE"
    echo ""
    echo "Press Ctrl+C to stop"
    echo ""

    wait $SERVER_PID
}

show_help() {
    cat <<EOF
Orchestra Orchestrator Startup Script

Usage: $0 [OPTIONS] [PROJECT_PATH]

Arguments:
    PROJECT_PATH              Path to the Orchestra project to manage.
                              Must contain .orchestra/config or .env file.
                              (default: auto-detect from current directory)

Options:
    -h, --help              Show this help message
    --reload                Enable auto-reload mode (development)
    --no-opencode-check     Skip OpenCode health check
    --skip-git-validation   Skip git repository validation
    --dry-run               Validate configuration without starting

Environment Variables:
    PROJECT_ROOT            Path to the project (alternative to argument)
    WORKSPACE_DIR           Path for agent workspace (default: \$PROJECT_ROOT/src)
    TESTS_DIR               Path for tests (default: \$PROJECT_ROOT/test)
    DOCS_DIR                Path for documentation (default: \$PROJECT_ROOT/docs)
    ARTIFACTS_DIR           Path for artifacts (default: \$PROJECT_ROOT/.orchestra/artifacts)
    PLAN_PATH               Path to plan file (default: \$ARTIFACTS_DIR/PLAN_STRATEGIST.yaml)
    OPENCODE_BASE_URL       OpenCode server URL (default: http://127.0.0.1:4096)
    MAX_CONCURRENCY         Maximum concurrent tasks (default: 2)
    MAX_PHASE_ATTEMPTS      Max attempts per phase (default: 3)
    WORKTREE_STRATEGY       Worktree strategy: per_task, disabled (default: per_task)
    WORKTREE_BASE_BRANCH    Base branch for worktrees (default: main)

Examples:
    $0 /path/to/my-project     # Start managing project at /path/to/my-project
    $0                          # Auto-detect project from current directory
    PROJECT_ROOT=/path/to/project $0  # Alternative: use environment variable
    $0 --reload                 # Start with auto-reload for development

EOF
}

main() {
    local skip_opencode_check=0
    local skip_git_validation=0
    local dry_run=0
    local project_path=""

    while [ $# -gt 0 ]; do
        case "$1" in
            -h|--help)
                show_help
                exit 0
                ;;
            --reload)
                export RELOAD=1
                shift
                ;;
            --no-opencode-check)
                skip_opencode_check=1
                shift
                ;;
            --skip-git-validation)
                skip_git_validation=1
                shift
                ;;
            --dry-run)
                dry_run=1
                shift
                ;;
            -*)
                error "Unknown option: $1"
                show_help
                exit 1
                ;;
            *)
                project_path="$1"
                shift
                ;;
        esac
    done

    PROJECT_ROOT=$(resolve_project_root "$project_path")
    if [ -z "$PROJECT_ROOT" ]; then
        error "No project path provided and could not auto-detect."
        echo ""
        echo "Provide a project path as argument or ensure the current directory"
        echo "contains .orchestra/config or .env file."
        echo ""
        show_help
        exit 1
    fi

    PROJECT_ROOT="${PROJECT_ROOT/#\~/$HOME}"
    if [[ "$PROJECT_ROOT" != /* ]]; then
        PROJECT_ROOT="$(pwd)/$PROJECT_ROOT"
    fi
    export PROJECT_ROOT

    load_project_config || true

    LOG_DIR="${LOG_DIR:-$PROJECT_ROOT/.orchestra/logs}"
    LOG_DIR="${LOG_DIR/#\~/$HOME}"
    if [[ "$LOG_DIR" != /* ]]; then
        LOG_DIR="$PROJECT_ROOT/$LOG_DIR"
    fi
    export LOG_DIR

    LOG_FILE="$LOG_DIR/startup.log"
    PID_FILE="$PROJECT_ROOT/.orchestra/orchestrator.pid"

    mkdir -p "$(dirname "$LOG_FILE")"
    mkdir -p "$(dirname "$PID_FILE")"

    log "========================================="
    log "  Orchestra Orchestrator Startup"
    log "========================================="
    log "Managing project: $PROJECT_ROOT"
    log "Log file: $LOG_FILE"

    if check_port $PORT; then
        warn "Port $PORT is already in use"
        stop_existing
    fi

    setup_virtualenv

    export ARTIFACTS_DIR="${ARTIFACTS_DIR:-$PROJECT_ROOT/.orchestra/artifacts}"
    export TESTS_DIR="${TESTS_DIR:-$PROJECT_ROOT/test}"
    export DOCS_DIR="${DOCS_DIR:-$PROJECT_ROOT/docs}"
    export WORKSPACE_DIR="${WORKSPACE_DIR:-$PROJECT_ROOT/src}"
    export PLAN_PATH="${PLAN_PATH:-$ARTIFACTS_DIR/PLAN_STRATEGIST.yaml}"
    export TESTS_MANIFEST_PATH="${TESTS_MANIFEST_PATH:-$ARTIFACTS_DIR/tests.yaml}"
    export DOCS_POLICY_PATH="${DOCS_POLICY_PATH:-$ARTIFACTS_DIR/DOCS_POLICY_ARCHITECT.yaml}"
    export STATE_DB="${STATE_DB:-$PROJECT_ROOT/.orchestra/state.db}"
    export WORKTREE_ROOT="${WORKTREE_ROOT:-$PROJECT_ROOT/.orchestra/worktrees}"
    export OPENCODE_DIRECTORY="${OPENCODE_DIRECTORY:-$WORKSPACE_DIR}"

    setup_directories

    if [ $skip_opencode_check -eq 0 ]; then
        check_opencode
    else
        info "Skipping OpenCode health check (--no-opencode-check)"
    fi

    if [ $skip_git_validation -eq 0 ]; then
        validate_git
    else
        info "Skipping git validation (--skip-git-validation)"
    fi

    setup_directories
    validate_project

    if [ $dry_run -eq 1 ]; then
        success "Dry run complete - all validations passed"
        exit 0
    fi

    start_server
}

main "$@"
