#!/usr/bin/env bash
set -euo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
readonly PID_FILE="$ROOT/.orchestra/orchestrator.pid"
readonly PORT=8000
readonly SHUTDOWN_TIMEOUT=30

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

error() {
    log "ERROR: $*" >&2
}

get_pid_by_port() {
    local port=$1
    lsof -nP -iTCP:$port -sTCP:LISTEN -t 2>/dev/null || true
}

get_pid_from_file() {
    if [ -f "$PID_FILE" ]; then
        cat "$PID_FILE" 2>/dev/null || true
    fi
}

find_orchestrator_pid() {
    local pid_by_port pid_by_file

    pid_by_port=$(get_pid_by_port $PORT)
    pid_by_file=$(get_pid_from_file)

    if [ -n "$pid_by_port" ]; then
        echo "$pid_by_port"
        return 0
    fi

    if [ -n "$pid_by_file" ]; then
        if kill -0 "$pid_by_file" 2>/dev/null; then
            echo "$pid_by_file"
            return 0
        fi
    fi

    return 1
}

stop_orchestrator() {
    local pid=$1
    local count=0

    log "Sending SIGTERM to PID $pid..."
    kill -TERM "$pid" 2>/dev/null || true

    while kill -0 "$pid" 2>/dev/null && [ $count -lt $SHUTDOWN_TIMEOUT ]; do
        sleep 1
        ((count++))
        if [ $((count % 5)) -eq 0 ]; then
            log "Waiting for shutdown... ($count/$SHUTDOWN_TIMEOUT s)"
        fi
    done

    if kill -0 "$pid" 2>/dev/null; then
        log "Process still running after ${SHUTDOWN_TIMEOUT}s, sending SIGKILL..."
        kill -9 "$pid" 2>/dev/null || true
        sleep 1
    fi

    if kill -0 "$pid" 2>/dev/null; then
        error "Failed to stop process $pid"
        return 1
    fi

    log "Orchestrator stopped successfully"
    return 0
}

cleanup_pid_file() {
    if [ -f "$PID_FILE" ]; then
        rm -f "$PID_FILE" 2>/dev/null || true
    fi
}

main() {
    log "Stopping Orchestra orchestrator..."

    local pid
    pid=$(find_orchestrator_pid)

    if [ -z "$pid" ]; then
        log "No orchestrator process found (port $PORT)"
        cleanup_pid_file
        exit 0
    fi

    log "Found orchestrator PID: $pid"

    stop_orchestrator "$pid"
    cleanup_pid_file

    log "Stop complete"
}

main "$@"
