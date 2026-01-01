#!/usr/bin/env bash
set -euo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
readonly LOG_FILE="$ROOT/.orchestra/logs/startup.log"
readonly PID_FILE="$ROOT/.orchestra/orchestrator.pid"
readonly PORT=8000
DEFAULT_OPENCODE_PORT=4096

ANSI_RED='\033[0;31m'
ANSI_GREEN='\033[0;32m'
ANSI_YELLOW='\033[1;33m'
ANSI_BLUE='\033[0;34m'
ANSI_RESET='\033[0m'

log() {
    local msg="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
    echo -e "${ANSI_BLUE}[START]${ANSI_RESET} $msg" | tee -a "$LOG_FILE"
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
    if [ -f "$PID_FILE" ]; then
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
        fail "Tests manifest not found: $TESTS_MANIFEST_PATH"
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

    check_dependency python3

    if [ ! -d "$SCRIPT_DIR/.venv" ]; then
        info "Creating new virtual environment..."
        python3 -m venv "$SCRIPT_DIR/.venv"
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
        if ! pip install --quiet --pre -r "$SCRIPT_DIR/requirements.txt" 2>&1 | grep -v "already satisfied" | grep -v "Requirement already satisfied" || true; then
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
    mkdir -p "$ARTIFACTS_DIR" "$LOG_DIR" "$TESTS_DIR" "$DOCS_DIR" "$(dirname "$STATE_DB")" "$(dirname "$LOG_FILE")"
    success "Directories ready"
}

auto_detect_project() {
    local search_root="${1:-$PWD}"
    local config_path="$search_root/.orchestra/config"
    local legacy_path="$search_root/.env"

    if [ -f "$config_path" ]; then
        echo "$search_root"
        return 0
    fi

    if [ -f "$legacy_path" ]; then
        echo "$search_root"
        return 0
    fi

    local parent
    parent=$(dirname "$search_root")
    if [ "$parent" != "$search_root" ] && [ "$parent" != "/" ]; then
        auto_detect_project "$parent"
    fi

    return 1
}

resolve_project_root() {
    local detected
    local project_root="${PROJECT_ROOT:-}"

    if [ -n "$project_root" ]; then
        echo "$project_root"
        return 0
    fi

    detected=$(auto_detect_project "$PWD")
    if [ -n "$detected" ]; then
        echo "$detected"
        return 0
    fi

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

    export ORCHESTRA_ROOT="${ORCHESTRA_ROOT:-$ROOT}"
    ORCHESTRA_ROOT="${ORCHESTRA_ROOT/#\~/$HOME}"
    export ORCHESTRA_ROOT

    detected=$(resolve_project_root)
    if [ -z "$detected" ]; then
        error "Could not auto-detect project. Set PROJECT_ROOT or ensure .orchestra/config exists."
        echo ""
        echo "Options:"
        echo "  1. Run init.sh in your project directory"
        echo "  2. Set PROJECT_ROOT environment variable"
        echo "  3. Run from a directory containing .orchestra/config"
        echo ""
        fail "Project root not found"
    fi

    PROJECT_ROOT="$detected"
    PROJECT_ROOT="${PROJECT_ROOT/#\~/$HOME}"
    if [[ "$PROJECT_ROOT" != /* ]]; then
        PROJECT_ROOT="$ORCHESTRA_ROOT/$PROJECT_ROOT"
    fi
    export PROJECT_ROOT

    info "Detected project at: $PROJECT_ROOT"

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

    export TESTS_MANIFEST_PATH="${TESTS_MANIFEST_PATH:-$ARTIFACTS_DIR/tests.yaml}"
    TESTS_MANIFEST_PATH="${TESTS_MANIFEST_PATH/#\~/$HOME}"
    export TESTS_MANIFEST_PATH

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
    export PYTHONPATH="${PYTHONPATH:-$ROOT/orchestrator}"

    log "Worktree strategy: $WORKTREE_STRATEGY"
    if [ "$WORKTREE_STRATEGY" = "per_task" ]; then
        log "  Base branch: $WORKTREE_BASE_BRANCH"
        log "  Worktree root: $WORKTREE_ROOT"
    fi

    cd "$SCRIPT_DIR"

    local RELOAD_FLAG=""
    if [ "${RELOAD:-0}" = "1" ]; then
        RELOAD_FLAG="--reload"
        info "Reload mode enabled (auto-reload on code changes)"
    fi

    trap 'log "Received shutdown signal"; stop_existing; cleanup_pid; exit 0' SIGINT SIGTERM

    uvicorn api.app:app --host 0.0.0.0 --port $PORT $RELOAD_FLAG --app-dir "$ROOT/orchestrator" 2>&1 | \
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

Usage: $0 [OPTIONS]

Options:
    -h, --help              Show this help message
    --reload                Enable auto-reload mode (development)
    --no-opencode-check     Skip OpenCode health check
    --skip-git-validation   Skip git repository validation
    --dry-run               Validate configuration without starting

Environment Variables:
    PROJECT_ROOT            Path to the project (required)
    WORKSPACE_DIR           Path for agent workspace (default: \$PROJECT_ROOT/src)
    TESTS_DIR              Path for tests (default: \$PROJECT_ROOT/test)
    DOCS_DIR               Path for documentation (default: \$PROJECT_ROOT/docs)
    ARTIFACTS_DIR          Path for artifacts (default: \$PROJECT_ROOT/.orchestra/artifacts)
    PLAN_PATH              Path to plan file (default: \$ARTIFACTS_DIR/PLAN_STRATEGIST.yaml)
    OPENCODE_BASE_URL      OpenCode server URL (default: http://127.0.0.1:4096)
    MAX_CONCURRENCY        Maximum concurrent tasks (default: 2)
    MAX_PHASE_ATTEMPTS     Max attempts per phase (default: 3)
    WORKTREE_STRATEGY      Worktree strategy: per_task, disabled (default: per_task)
    WORKTREE_BASE_BRANCH   Base branch for worktrees (default: main)

Examples:
    $0                                    # Start with defaults
    PROJECT_ROOT=/my/project $0           # Start for specific project
    $0 --reload                           # Start with auto-reload
    $0 --dry-run                          # Validate configuration only

EOF
}

main() {
    local skip_opencode_check=0
    local skip_git_validation=0
    local dry_run=0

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
            *)
                error "Unknown option: $1"
                show_help
                exit 1
                ;;
        esac
    done

    mkdir -p "$(dirname "$LOG_FILE")"

    log "========================================="
    log "  Orchestra Orchestrator Startup"
    log "========================================="
    log "Log file: $LOG_FILE"

    if [ -f "$ROOT/.env" ]; then
        info "Loading environment from $ROOT/.env"
        # shellcheck disable=SC1090
        . "$ROOT/.env"
        # Export all variables for child processes
        export PROJECT_ROOT WORKSPACE_DIR TESTS_DIR DOCS_DIR ARTIFACTS_DIR
        export DOCS_POLICY_PATH PLAN_PATH TESTS_MANIFEST_PATH LOG_DIR STATE_DB
        export OPENCODE_HOST OPENCODE_PORT OPENCODE_BASE_URL
        export OPENCODE_MODEL_PROVIDER OPENCODE_MODEL_ID OPENCODE_MODEL_POOL
        export OPENCODE_WAIT_SECONDS OPENCODE_TIMEOUT OPENCODE_DIRECTORY
        export MAX_CONCURRENCY MAX_PHASE_ATTEMPTS WORKTREE_STRATEGY
        export WORKTREE_ROOT WORKTREE_BASE_BRANCH WORKTREE_AUTO_MERGE
    fi

    if check_port $PORT; then
        warn "Port $PORT is already in use"
        stop_existing
    fi

    setup_virtualenv

    export OPENCODE_BASE_URL="${OPENCODE_BASE_URL:-http://127.0.0.1:${OPENCODE_PORT:-$DEFAULT_OPENCODE_PORT}}"
    setup_directories

    if [ $skip_opencode_check -eq 0 ]; then
        check_opencode
    else
        info "Skipping OpenCode health check (--no-opencode-check)"
    fi

    if [ $skip_git_validation -eq 0 ]; then
        detected=$(resolve_project_root)
        if [ -z "$detected" ]; then
            if [ $dry_run -eq 1 ]; then
                success "Dry run complete - all validations passed"
                exit 0
            fi
            fail "PROJECT_ROOT must be set and contain .orchestra/config"
        fi
        PROJECT_ROOT="$detected"
        PROJECT_ROOT="${PROJECT_ROOT/#\~/$HOME}"
        if [[ "$PROJECT_ROOT" != /* ]]; then
            PROJECT_ROOT="$ROOT/$PROJECT_ROOT"
        fi
        export PROJECT_ROOT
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
