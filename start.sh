#!/usr/bin/env bash
set -euo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly ORCHESTRA_ROOT="$SCRIPT_DIR"
readonly REGISTRY_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/orchestra/projects.json"
LOG_FILE="${LOG_FILE:-/dev/null}"

ANSI_RED='\033[0;31m'
ANSI_GREEN='\033[0;32m'
ANSI_YELLOW='\033[1;33m'
ANSI_BLUE='\033[0;34m'
ANSI_CYAN='\033[0;36m'
ANSI_RESET='\033[0m'

log() {
    echo -e "${ANSI_BLUE}[START]${ANSI_RESET} $*"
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
    exit 1
}

load_registry() {
    if [ -f "$REGISTRY_FILE" ]; then
        cat "$REGISTRY_FILE"
    else
        echo '{"projects": {}}'
    fi
}

save_registry() {
    local content="$1"
    mkdir -p "$(dirname "$REGISTRY_FILE")"
    echo "$content" > "$REGISTRY_FILE"
}

list_registered_projects() {
    local registry
    registry=$(load_registry)
    echo "$registry" | python3 -c "
import json
import sys
data = json.load(sys.stdin)
projects = data.get('projects', {})
for name, config in projects.items():
    path = config.get('path', '')
    active = config.get('is_active', False)
    marker = '*' if active else ' '
    print(f'{marker} {name}: {path}')
" 2>/dev/null || echo "  No projects registered"
}

get_project_ports() {
    local name="$1"
    local registry
    registry=$(load_registry)
    python3 -c "
import json
import sys
data = json.load(sys.stdin)
projects = data.get('projects', {})
config = projects.get('$name', {})
if config:
    print(f\"{config.get('opencode_port', 4096)} {config.get('orchestrator_port', 8000)} {config.get('web_port', 5173)}\")
" 2>/dev/null || echo "4096 8000 5173"
}

register_project() {
    local path="$1"
    local name="${2:-}"
    local opencode_port="${3:-4096}"
    local orchestrator_port="${4:-8000}"
    local web_port="${5:-5173}"

    path="${path/#\~/$HOME}"

    if [ ! -d "$path" ]; then
        error "Project directory does not exist: $path"
        return 1
    fi

    if [ ! -f "$path/.orchestra/config" ] && [ ! -f "$path/.env" ]; then
        error "Path is not an Orchestra project (missing .orchestra/config or .env): $path"
        return 1
    fi

    if [ -z "$name" ]; then
        name=$(basename "$path")
    fi

    local registry
    registry=$(load_registry)
    local new_entry=$(cat <<EOF
{
    "name": "$name",
    "path": "$path",
    "opencode_port": $opencode_port,
    "orchestrator_port": $orchestrator_port,
    "web_port": $web_port
}
EOF
)

    echo "$registry" | python3 -c "
import json
import sys
data = json.load(sys.stdin)
projects = data.get('projects', {})

import uuid
project_name = sys.stdin.read().strip()
if project_name in projects and projects[project_name]['path'] != '$path':
    project_name = project_name + '_' + '${uuid:0:8}'

projects[project_name] = $new_entry
data['projects'] = projects
print(json.dumps(data, indent=2))
" 2>/dev/null || {
        local temp_file=$(mktemp)
        echo "$registry" > "$temp_file"
        python3 -c "
import json
import sys
with open('$temp_file') as f:
    data = json.load(f)
projects = data.get('projects', {})
name = '$name'
if name in projects and projects[name]['path'] != '$path':
    import uuid
    name = name + '_' + uuid.uuid4().hex[:8]
projects[name] = $new_entry
data['projects'] = projects
print(json.dumps(data, indent=2))
"
    }

    success "Registered project: $name at $path"
}

show_help() {
    cat <<EOF
Orchestra - Multi-Agent Orchestration Pipeline

Usage: $0 [OPTIONS] [PROJECT_PATH]

Arguments:
    PROJECT_PATH              Path to the Orchestra project to manage.
                              Must contain .orchestra/config or .env file.
                              (default: interactive project selection)

Options:
    -h, --help                Show this help message
    --opencode-port PORT      Port for OpenCode server (default: 4096)
    --orchestrator-port PORT  Port for Orchestrator API (default: 8000)
    --web-port PORT           Port for Web UI (default: 5173)
    --no-opencode-check       Skip OpenCode health check
    --dry-run                 Validate configuration without starting
    --select                  Interactively select a project
    --register PATH           Register a new project at PATH
    --list                    List registered projects
    --init                    Initialize a new Orchestra project

Environment Variables:
    PROJECT_ROOT              Path to the project (alternative to argument)

Examples:
    $0 /path/to/my-project    # Start managing project at /path/to/my-project
    $0 --select               # Interactively select a project
    $0 --list                 # List registered projects
    $0 --register /path/to/project  # Register a new project
    $0 --init                 # Initialize a new Orchestra project

For more information, see:
    ./orchestrator/start.sh --help    # Orchestrator options
    ./web/                            # Web UI configuration

EOF
}

resolve_project_path() {
    local path="${1:-}"

    if [ -n "$path" ]; then
        echo "$path"
        return 0
    fi

    if [ -n "${PROJECT_ROOT:-}" ]; then
        echo "$PROJECT_ROOT"
        return 0
    fi

    local search="$PWD"
    while [ "$search" != "/" ] && [ "$search" != "" ]; do
        if [ -f "$search/.orchestra/config" ] || [ -f "$search/.env" ]; then
            echo "$search"
            return 0
        fi
        search=$(dirname "$search")
    done

    return 1
}

select_project_interactive() {
    echo "" >&2
    echo -e "${ANSI_CYAN}========================================${ANSI_RESET}" >&2
    echo -e "${ANSI_CYAN}  Select an Orchestra Project${ANSI_RESET}" >&2
    echo -e "${ANSI_CYAN}========================================${ANSI_RESET}" >&2
    echo "" >&2

    local registry
    registry=$(load_registry)
    local project_count
    project_count=$(echo "$registry" | python3 -c "import json, sys; data = json.load(sys.stdin); print(len(data.get('projects', {})))" 2>/dev/null || echo "0")

    if [ "$project_count" -eq 0 ]; then
        echo "No projects registered." >&2
        echo "" >&2
        echo "Options:" >&2
        echo "  [1] Register an existing Orchestra project" >&2
        echo "  [2] Initialize a new Orchestra project" >&2
        echo "  [3] Exit" >&2
        echo "" >&2
        read -p "Select option [1-3]: " option
        case "$option" in
            1)
                echo "" >&2
                read -p "Enter project path: " project_path
                if [ -n "$project_path" ]; then
                    register_project "$project_path"
                else
                    error "No path provided"
                fi
                ;;
            2)
                echo "Run: $0 --init" >&2
                ;;
            3)
                echo "Exiting." >&2
                exit 0
                ;;
            *)
                error "Invalid option"
                exit 1
                ;;
        esac
        return 1
    fi

    echo "Registered projects:" >&2
    echo "" >&2
    local i=1
    local project_names=()
    while IFS= read -r line; do
        echo "  [$i] $line" >&2
        project_names+=("$line")
        ((i++))
    done < <(list_registered_projects)

    echo "" >&2
    echo "  [n] Register new project" >&2
    echo "  [i] Initialize new project" >&2
    echo "  [q] Exit" >&2
    echo "" >&2

    read -p "Select project [1-$((i-1))/n/i/q]: " selection

    case "$selection" in
        n|N)
            echo "" >&2
            read -p "Enter project path to register: " project_path
            if [ -n "$project_path" ]; then
                register_project "$project_path"
            else
                error "No path provided"
            fi
            return 1
            ;;
        i|I)
            echo "Run: $0 --init" >&2
            return 1
            ;;
        q|Q)
            echo "Exiting." >&2
            return 2
            ;;
        *)
            if [[ "$selection" =~ ^[0-9]+$ ]] && [ "$selection" -ge 1 ] && [ "$selection" -lt "$i" ]; then
                local selected="${project_names[$((selection-1))]}"
                local project_name=$(echo "$selected" | sed 's/^[* ] //' | cut -d':' -f1)
                echo "$registry" | python3 -c "
import json
import sys
data = json.load(sys.stdin)
for name in data.get('projects', {}):
    if name == '$project_name':
        print(data['projects'][name]['path'])
        break
"
                return 0
            else
                error "Invalid selection"
                return 1
            fi
            ;;
    esac
}

start_services() {
    local project_path="$1"
    local opencode_port="$2"
    local orchestrator_port="$3"
    local web_port="$4"

    info "Managing project at: $project_path"

    LOG_DIR="$project_path/.orchestra/logs"
    LOG_FILE="$LOG_DIR/startup.log"
    mkdir -p "$LOG_DIR"

    log "========================================="
    log "  Orchestra Startup"
    log "========================================="
    log "Project: $project_path"
    log "Log file: $LOG_FILE"

    export PROJECT_ROOT="$project_path"
    export LOG_DIR
    export OPENCODE_PORT="$opencode_port"
    export OPENCODE_HOST="127.0.0.1"

    log "Starting OpenCode on port $opencode_port..."
    (cd "$project_path" && nohup opencode web --hostname "$OPENCODE_HOST" --port "$opencode_port" > "$LOG_DIR/opencode.out" 2>&1) &
    local opencode_pid=$!
    log "OpenCode PID: $opencode_pid"

    log "Starting Orchestrator on port $orchestrator_port..."
    nohup "$SCRIPT_DIR/orchestrator/start.sh" "$project_path" > "$LOG_DIR/orchestrator.out" 2>&1 &
    local orch_pid=$!
    log "Orchestrator PID: $orch_pid"

    log "Starting Web UI on port $web_port..."
    cd "$SCRIPT_DIR/web"
    if [ ! -x node_modules/.bin/vite ]; then
        info "Installing npm dependencies..."
        npm install
    fi
    nohup npm run dev -- --host "$OPENCODE_HOST" --port "$web_port" > "$LOG_DIR/web.out" 2>&1 &
    local web_pid=$!
    log "Web PID: $web_pid"

    echo ""
    echo "============================================"
    echo "  Orchestra is running!"
    echo "============================================"
    echo ""
    echo "  Project:      $project_path"
    echo "  OpenCode:     http://localhost:$opencode_port"
    echo "  Orchestrator: http://localhost:$orchestrator_port"
    echo "  Web UI:       http://localhost:$web_port"
    echo "  Logs:         $LOG_DIR"
    echo ""
    echo "Press Ctrl+C to stop all services"
    echo ""

    wait
}

main() {
    local project_path=""
    local opencode_port="4096"
    local orchestrator_port="8000"
    local web_port="5173"
    local skip_opencode_check=0
    local dry_run=0
    local interactive_select=0
    local register_path=""
    local init_project=0
    local explicit_path=0

    while [ $# -gt 0 ]; do
        case "$1" in
            -h|--help)
                show_help
                exit 0
                ;;
            --opencode-port)
                opencode_port="$2"
                shift 2
                ;;
            --orchestrator-port)
                orchestrator_port="$2"
                shift 2
                ;;
            --web-port)
                web_port="$2"
                shift 2
                ;;
            --no-opencode-check)
                skip_opencode_check=1
                shift
                ;;
            --dry-run)
                dry_run=1
                shift
                ;;
            --select)
                interactive_select=1
                shift
                ;;
            --register)
                register_path="$2"
                shift 2
                ;;
            --list)
                echo ""
                echo "Registered projects:"
                echo ""
                list_registered_projects
                echo ""
                exit 0
                ;;
            --init)
                init_project=1
                shift
                ;;
            -*)
                error "Unknown option: $1"
                show_help
                exit 1
                ;;
            *)
                project_path="$1"
                explicit_path=1
                shift
                ;;
        esac
    done

    if [ $init_project -eq 1 ]; then
        "$SCRIPT_DIR/init.sh"
        exit $?
    fi

    if [ -n "$register_path" ]; then
        register_project "$register_path"
        exit $?
    fi

    if [ $interactive_select -eq 1 ] || [ $explicit_path -eq 0 ]; then
        while true; do
            project_path=$(select_project_interactive)
            ret=$?
            if [ $ret -eq 0 ]; then
                break
            elif [ $ret -eq 2 ]; then
                exit 0
            fi
        done
    else
        project_path=$(resolve_project_path "$project_path")
    fi

    if [ -z "$project_path" ]; then
        if [ $interactive_select -eq 1 ]; then
            fail "No project selected"
        else
            fail "Project directory does not exist: $project_path"
        fi
    fi

    project_path="${project_path/#\~/$HOME}"
    if [[ "$project_path" != /* ]]; then
        project_path="$(pwd)/$project_path"
    fi

    if [ ! -d "$project_path" ]; then
        error "Project directory does not exist: $project_path"
        exit 1
    fi

    if [ ! -f "$project_path/.orchestra/config" ] && [ ! -f "$project_path/.env" ]; then
        error "Project must contain .orchestra/config or .env file: $project_path"
        exit 1
    fi

    if [ $dry_run -eq 1 ]; then
        success "Dry run complete - project path is valid"
        exit 0
    fi

    start_services "$project_path" "$opencode_port" "$orchestrator_port" "$web_port"
}

main "$@"
