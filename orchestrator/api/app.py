#!/usr/bin/env python3
"""Minimal FastAPI control plane for Python orchestrator."""
import asyncio
import json
import logging
import logging.handlers
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from infra.config import load_config, ModelSpec  # noqa: E402
from infra.opencode_adapter import OpencodeAdapter  # noqa: E402
from infra.performance_metrics import (
    calculate_performance_metrics,
    calculate_agent_metrics,
    calculate_phase_metrics,
    format_metrics_summary,
    AgentMetrics,
    PhaseMetrics,
    PerformanceMetrics,
)  # noqa: E402
from engine.scheduler import Scheduler  # noqa: E402
from engine.worktrees import WorktreeConfig, WorktreeManager  # noqa: E402
from engine.state_machine import StateMachine  # noqa: E402
from infra.store import Store  # noqa: E402
from infra.event_bus import EventBus  # noqa: E402
from project_handler import ProjectHandler  # noqa: E402

config = load_config()
PLAN_PATH = str(config.plan_path)
OPENCODE_BASE_URL = config.opencode_base_url
MAX_CONCURRENCY = config.max_concurrency
OPENCODE_TIMEOUT = config.opencode_timeout
DB_PATH = str(config.state_db)
LOG_DIR = str(config.log_dir)

api_log_dir = Path(LOG_DIR)
api_log_dir.mkdir(parents=True, exist_ok=True)

LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

logging.basicConfig(
    level=logging.INFO,
    format=LOG_FORMAT,
    datefmt=DATE_FORMAT,
)

orchestrator_log_path = api_log_dir / "orchestrator.log"
api_log_path = api_log_dir / "orchestrator_api.log"
opencode_log_path = api_log_dir / "opencode.log"

orchestrator_logger = logging.getLogger("orchestrator")
orchestrator_logger.setLevel(logging.INFO)
if orchestrator_logger.handlers:
    for handler in list(orchestrator_logger.handlers):
        orchestrator_logger.removeHandler(handler)
file_handler = logging.handlers.RotatingFileHandler(
    orchestrator_log_path, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
)
file_handler.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
orchestrator_logger.addHandler(file_handler)

api_logger = logging.getLogger("orchestrator.api")
api_logger.setLevel(logging.INFO)
for handler in list(api_logger.handlers):
    api_logger.removeHandler(handler)
api_file_handler = logging.handlers.RotatingFileHandler(
    api_log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
)
api_file_handler.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
api_logger.addHandler(api_file_handler)
api_logger.propagate = False

opencode_logger = logging.getLogger("orchestrator.opencode")
opencode_logger.setLevel(logging.DEBUG)
for handler in list(opencode_logger.handlers):
    opencode_logger.removeHandler(handler)
opencode_file_handler = logging.handlers.RotatingFileHandler(
    opencode_log_path, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
)
opencode_file_handler.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
opencode_logger.addHandler(opencode_file_handler)

logger = api_logger

app = FastAPI(title="Orchestrator API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

event_bus = EventBus()
store = Store(DB_PATH, LOG_DIR, event_bus)
state_machine = StateMachine(config.artifacts_dir)
opencode_client = OpencodeAdapter(
    base_url=OPENCODE_BASE_URL,
    directory=str(config.opencode_directory),
    model_provider=config.opencode_model_provider,
    model_id=config.opencode_model_id,
    wait_seconds=config.opencode_wait_seconds,
    timeout=OPENCODE_TIMEOUT,
)
worktree_config = WorktreeConfig(
    enabled=config.worktree_strategy == "per_task",
    root=config.worktree_root,
    base_branch=config.worktree_base_branch,
    auto_merge=config.worktree_auto_merge,
)
worktree_manager = WorktreeManager(
    config.project_root,
    worktree_config,
    store=store,
    docs_dir=config.docs_dir,
)
mediator_model = ModelSpec(
    config.mediator_model_provider or "openai",
    config.mediator_model_id or "gpt-5.2-pro",
)
scheduler = Scheduler(
    store,
    PLAN_PATH,
    opencode_client,
    state_machine,
    MAX_CONCURRENCY,
    config.max_phase_attempts,
    config.opencode_wait_seconds,
    config.artifacts_dir,
    config.project_root,
    config.workspace_dir,
    config.tests_dir,
    config.docs_dir,
    config.tests_manifest_path,
    config.docs_policy_path,
    config.plan_repair_max_attempts,
    worktree_manager=worktree_manager,
    model_pool=list(config.opencode_model_pool),
    plan_repair_model=config.plan_repair_model,
    mediator_model=mediator_model,
)

@dataclass(frozen=True)
class SystemIssue:
    code: str
    message: str
    severity: str


_system_status_cache: dict[str, object] = {
    "signature": None,
    "status": "ok",
    "issues": [],
    "log_ref": None,
    "checked_at": 0.0,
}


def _run_git(args: list[str]) -> tuple[int, str, str]:
    try:
        result = subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
        )
        return result.returncode, result.stdout.strip(), result.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def _evaluate_system_preflight() -> tuple[str, list[SystemIssue]]:
    issues: list[SystemIssue] = []

    if worktree_config.enabled:
        project_root = config.project_root
        if not (project_root / ".git").exists():
            issues.append(SystemIssue(
                code="git.repo.missing",
                message="Project is not a git repository; worktree mode requires a git repo.",
                severity="blocked",
            ))
        else:
            code, _stdout, _stderr = _run_git(["git", "-C", str(project_root), "rev-parse", "--verify", "HEAD"])
            if code != 0:
                issues.append(SystemIssue(
                    code="git.repo.no_commits",
                    message="Repository has no commits; create an initial commit to enable worktrees.",
                    severity="blocked",
                ))
            base_branch = (config.worktree_base_branch or "").strip()
            if base_branch:
                code, _stdout, _stderr = _run_git([
                    "git",
                    "-C",
                    str(project_root),
                    "rev-parse",
                    "--verify",
                    f"refs/heads/{base_branch}",
                ])
                if code != 0:
                    issues.append(SystemIssue(
                        code="git.base_branch.missing",
                        message=f"Base branch '{base_branch}' does not exist; falling back to current branch.",
                        severity="warning",
                    ))

    status = "ok"
    if any(issue.severity == "blocked" for issue in issues):
        status = "blocked"
    elif issues:
        status = "warning"
    return status, issues


def _record_system_status(status: str, issues: list[SystemIssue]) -> Optional[str]:
    signature = json.dumps(
        [
            {"code": issue.code, "severity": issue.severity, "message": issue.message}
            for issue in issues
        ],
        ensure_ascii=True,
        sort_keys=True,
    )
    if signature == _system_status_cache.get("signature"):
        return _system_status_cache.get("log_ref")  # type: ignore[return-value]

    _system_status_cache["signature"] = signature

    log_ref: Optional[str] = None
    if status == "blocked":
        log_id = store.add_log_event(
            "error",
            "system.preflight.blocked",
            None,
            issues=[issue.__dict__ for issue in issues],
        )
        log_ref = f"system-{log_id}"
    elif status == "warning":
        log_id = store.add_log_event(
            "warn",
            "system.preflight.warning",
            None,
            issues=[issue.__dict__ for issue in issues],
        )
        log_ref = f"system-{log_id}"
    else:
        log_id = store.add_log_event("info", "system.preflight.cleared", None)
        log_ref = f"system-{log_id}"

    _system_status_cache["log_ref"] = log_ref
    return log_ref


def get_system_status(force: bool = False) -> dict[str, object]:
    now = time.time()
    if not force and now - float(_system_status_cache.get("checked_at") or 0.0) < 2.0:
        return {
            "system_status": _system_status_cache.get("status"),
            "system_issues": _system_status_cache.get("issues"),
            "system_log_ref": _system_status_cache.get("log_ref"),
        }

    status, issues = _evaluate_system_preflight()
    log_ref = _record_system_status(status, issues)

    _system_status_cache["status"] = status
    _system_status_cache["issues"] = [issue.__dict__ for issue in issues]
    _system_status_cache["log_ref"] = log_ref
    _system_status_cache["checked_at"] = now

    return {
        "system_status": status,
        "system_issues": [issue.__dict__ for issue in issues],
        "system_log_ref": log_ref,
    }


def require_system_ready() -> None:
    status_payload = get_system_status(force=True)
    if status_payload.get("system_status") == "blocked":
        issues = status_payload.get("system_issues", [])
        primary_message = "System blocked."
        if issues:
            primary_message = issues[0].get("message", primary_message) if isinstance(issues[0], dict) else primary_message
        raise HTTPException(
            status_code=409,
            detail={
                "code": "system.preflight.blocked",
                "message": primary_message,
                "issues": issues,
                "log_ref": status_payload.get("system_log_ref"),
            },
        )


class RunRequest(BaseModel):
    max_concurrency: int | None = None

    @classmethod
    def validate_max_concurrency(cls, v: int | None) -> int | None:
        if v is not None and (v < 1 or v > 20):
            raise HTTPException(400, "max_concurrency must be between 1 and 20")
        return v


@app.on_event("startup")
async def startup() -> None:
    for path in (
        config.workspace_dir,
        config.tests_dir,
        config.docs_dir,
        config.opencode_directory,
        config.artifacts_dir,
        config.worktree_root,
    ):
        try:
            path.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            logger.warning("Failed to ensure directory exists: %s (%s)", path, exc)

    store.init_db()
    logger.info("orchestrator startup plan_path=%s db=%s log_dir=%s", PLAN_PATH, DB_PATH, LOG_DIR)
    worktree_manager.initialize()
    await event_bus.start()


@app.on_event("shutdown")
async def shutdown() -> None:
    await event_bus.stop()


@app.middleware("http")
async def log_requests(request, call_next):  # type: ignore[no-untyped-def]
    if request.url.path in ["/api/ws"]:
        return await call_next(request)
    
    start = time.perf_counter()
    try:
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "%s %s %s %.1fms",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response
    except Exception:
        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.exception(
            "Unhandled error %s %s %.1fms",
            request.method,
            request.url.path,
            elapsed_ms,
        )
        raise


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"error": str(exc)})


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}

@app.get("/api/status")
def status() -> dict:
    if scheduler.running and scheduler.paused:
        state = "paused"
    elif scheduler.running:
        state = "running"
    else:
        state = "idle"
    system_status = get_system_status()
    return {
        "status": state,
        "running": scheduler.running,
        "paused": scheduler.paused,
        **system_status,
    }


@app.post("/api/messages")
def add_message_event(
    task_id: str | None = None,
    session_id: str | None = None,
    message_id: str | None = None,
    role: str | None = None,
    agent_name: str | None = None,
    content: str | None = None,
    message_type: str | None = None,
    done: bool = False,
    correlation_id: str | None = None,
) -> dict:
    try:
        msg_id = store.add_message_event(
            task_id=task_id,
            session_id=session_id,
            message_id=message_id,
            role=role,
            agent_name=agent_name,
            content=content,
            message_type=message_type,
            done=done,
            correlation_id=correlation_id,
        )
        return {"status": "stored", "id": msg_id}
    except Exception as exc:
        raise HTTPException(400, f"failed to store message: {exc}") from exc


@app.get("/api/messages")
def list_messages(limit: int = 500) -> dict:
    try:
        events = store.list_message_events(limit=limit)
        return {"events": events}
    except Exception as exc:
        raise HTTPException(400, f"failed to list messages: {exc}") from exc


@app.post("/api/plan/load")
def load_plan() -> dict:
    try:
        require_system_ready()
        scheduler.load_plan_into_store()
    except FileNotFoundError as exc:
        raise HTTPException(404, f"plan file not found: {exc.filename}") from exc
    except Exception as exc:
        raise HTTPException(400, f"failed to load plan: {exc}") from exc
    return {"status": "loaded"}


@app.post("/api/run")
async def run(req: RunRequest | None = None) -> dict:
    require_system_ready()
    if req and req.max_concurrency is not None:
        if req.max_concurrency < 1 or req.max_concurrency > 20:
            raise HTTPException(400, "max_concurrency must be between 1 and 20")
        scheduler.max_concurrency = req.max_concurrency
    if scheduler.running:
        raise HTTPException(409, "scheduler already running")
    asyncio.create_task(scheduler.run_loop())
    return {"status": "started"}


@app.post("/api/stop")
def stop() -> dict:
    scheduler.stop()
    store.mark_in_progress_stopped("stopped by user")
    store.add_log_event(
        "warn",
        "scheduler.stop_requested",
        None,
        step="scheduler",
        reason="stopped by user",
    )
    return {"status": "stopping"}

@app.post("/api/pause")
def pause() -> dict:
    if not scheduler.running:
        raise HTTPException(409, "scheduler not running")
    scheduler.pause()
    store.add_log_event("info", "scheduler.paused", None, step="scheduler")
    return {"status": "paused"}

@app.post("/api/resume")
def resume() -> dict:
    if not scheduler.running:
        raise HTTPException(409, "scheduler not running")
    scheduler.resume()
    store.add_log_event("info", "scheduler.resumed", None, step="scheduler")
    return {"status": "running"}

@app.post("/api/reset")
def reset() -> dict:
    scheduler.stop()
    store.reset()
    return {"status": "reset"}

@app.post("/api/logs/clear")
def clear_logs() -> dict:
    store.clear_logs()
    return {"status": "cleared"}


@app.get("/api/tasks")
def list_tasks() -> list[dict]:
    return store.list_tasks()

@app.get("/api/logs")
def list_logs() -> list[dict]:
    return store.list_logs()

@app.get("/api/agent-logs")
def list_agent_logs(limit: int = Query(200, ge=1, le=2000)) -> list[dict]:
    return store.list_agent_logs(limit=limit)

@app.get("/api/agent-logs/export")
def export_agent_logs(
    task_id: str | None = Query(None),
    phase: str | None = Query(None),
    agent_name: str | None = Query(None),
    error_category: str | None = Query(None),
    format: str = Query("json", pattern="^(json|csv)$"),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
) -> dict:
    """
    Export agent logs with optional filters.

    Query parameters:
    - task_id: Filter by task ID
    - phase: Filter by phase (implement, review, patch, qa, docs, integrate)
    - agent_name: Filter by agent name
    - error_category: Filter by error category
    - format: Output format - json or csv (default: json)
    - start_date: Start date in ISO format (e.g., 2024-01-01T00:00:00Z)
    - end_date: End date in ISO format (e.g., 2024-01-31T23:59:59Z)
    """
    logs = store.list_agent_logs(limit=10000)

    filtered_logs = logs
    if task_id:
        filtered_logs = [log for log in filtered_logs if log.get("task_id") == task_id]
    if phase:
        normalized_phase = phase.strip().lower()
        if normalized_phase == "mediate":
            normalized_phase = "integrate"
        filtered_logs = [log for log in filtered_logs if log.get("phase") == normalized_phase]
    if agent_name:
        filtered_logs = [log for log in filtered_logs if log.get("agent_name") == agent_name]
    if error_category:
        filtered_logs = [log for log in filtered_logs if log.get("error_category") == error_category]

    if start_date:
        try:
            start_dt = datetime.fromisoformat(start_date)
            filtered_logs = [log for log in filtered_logs if datetime.fromisoformat(log["ts"]) >= start_dt]
        except ValueError:
            pass

    if end_date:
        try:
            end_dt = datetime.fromisoformat(end_date)
            filtered_logs = [log for log in filtered_logs if datetime.fromisoformat(log["ts"]) <= end_dt]
        except ValueError:
            pass

    if format == "csv":
        csv_data = "id,ts,task_id,phase,agent_name,model_provider,model_id,source,prompt_summary,correlation_id,error_type,error_category,retryable,tokens_in,tokens_out,duration_ms,attempt,is_timeout\n"
        for log in filtered_logs:
            csv_data += f"{log['id']},{log['ts']},{log.get('task_id', '')},{log.get('phase', '')},{log.get('agent_name', '')},{log.get('model_provider', '')},{log.get('model_id', '')},{log['source']},{log.get('prompt_summary', '')},{log.get('correlation_id', '')},{log.get('error_type', '')},{log.get('error_category', '')},{log.get('retryable', '')},{log.get('tokens_in', '')},{log.get('tokens_out', '')},{log.get('duration_ms', '')},{log.get('attempt', '')},{log.get('is_timeout', '')}\n"
        return {
            "format": "csv",
            "count": len(filtered_logs),
            "data": csv_data,
        }

    return {
        "format": "json",
        "count": len(filtered_logs),
        "data": filtered_logs,
    }

@app.get("/api/logs/export")
def export_logs(
    level: str | None = Query(None),
    task_id: str | None = Query(None),
    format: str = Query("json", pattern="^(json|csv)$"),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
) -> dict:
    """
    Export system logs with optional filters.

    Query parameters:
    - level: Filter by log level (info, warn, error)
    - task_id: Filter by task ID
    - format: Output format - json or csv (default: json)
    - start_date: Start date in ISO format
    - end_date: End date in ISO format
    """
    logs = store.list_logs(limit=10000)

    filtered_logs = logs
    if level:
        filtered_logs = [log for log in filtered_logs if log.get("level") == level]
    if task_id:
        filtered_logs = [log for log in filtered_logs if log.get("task_id") == task_id]

    if start_date:
        try:
            start_dt = datetime.fromisoformat(start_date)
            filtered_logs = [log for log in filtered_logs if datetime.fromisoformat(log["ts"]) >= start_dt]
        except ValueError:
            pass

    if end_date:
        try:
            end_dt = datetime.fromisoformat(end_date)
            filtered_logs = [log for log in filtered_logs if datetime.fromisoformat(log["ts"]) <= end_dt]
        except ValueError:
            pass

    if format == "csv":
        csv_data = "id,ts,task_id,level,message\n"
        for log in filtered_logs:
            csv_data += f"{log['id']},{log['ts']},{log.get('task_id', '')},{log['level']},{log['message']}\n"
        return {
            "format": "csv",
            "count": len(filtered_logs),
            "data": csv_data,
        }

    return {
        "format": "json",
        "count": len(filtered_logs),
        "data": filtered_logs,
    }


@app.websocket("/api/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """
    WebSocket endpoint for real-time orchestrator events.

    This replaces SSE for better bidirectional communication
    and reduced latency.
    """
    await websocket.accept()
    await event_bus.subscribe_websocket(websocket)


@app.get("/api/stream")
async def stream_events(request: Request) -> StreamingResponse:
    async def event_generator():
        # Send initial state or a "connected" event
        yield f"event: connected\ndata: {json.dumps({'status': 'connected'})}\n\n"
        
        async for event in event_bus.subscribe():
            if await request.is_disconnected():
                break
            
            if event['type'] == 'heartbeat':
                yield ": keep-alive\n\n"
                continue

            data = json.dumps(event['data'], default=str)
            yield f"event: {event['type']}\ndata: {data}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")

@app.get("/api/opencode/events")
def opencode_events() -> StreamingResponse:
    def stream() -> Iterator[bytes]:
        backoff = 1.0
        while True:
            req = urllib.request.Request(
                f"{OPENCODE_BASE_URL.rstrip('/')}/global/event",
                headers={"Accept": "text/event-stream"},
                method="GET",
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    backoff = 1.0
                    event_name: str | None = None
                    data_lines: list[str] = []

                    for raw_line in resp:
                        line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                        if line == "":
                            if not data_lines and not event_name:
                                continue
                            data = "\n".join(data_lines)
                            payload: dict[str, object]
                            try:
                                parsed = json.loads(data)
                            except json.JSONDecodeError:
                                parsed = None
                            if isinstance(parsed, dict):
                                directory = parsed.get("directory")
                                inner = parsed.get("payload") if isinstance(parsed.get("payload"), dict) else None
                                if inner and isinstance(inner.get("type"), str):
                                    payload = {
                                        "type": inner.get("type"),
                                        "properties": inner.get("properties"),
                                        "directory": directory,
                                        "payload": inner,
                                    }
                                else:
                                    if "type" not in parsed and event_name:
                                        parsed["type"] = event_name
                                    elif "type" not in parsed:
                                        parsed["type"] = "message"
                                    if directory is not None and "directory" not in parsed:
                                        parsed["directory"] = directory
                                    payload = parsed
                            else:
                                payload = {
                                    "type": event_name or "message",
                                    "properties": {"data": data},
                                }
                            text = json.dumps(payload, ensure_ascii=True)
                            yield f"event: message\ndata: {text}\n\n".encode("utf-8")
                            event_name = None
                            data_lines = []
                            continue

                        if line.startswith(":"):
                            continue
                        if line.startswith("id:") or line.startswith("retry:"):
                            continue
                        if line.startswith("event:"):
                            event_name = line[6:].strip()
                            continue
                        if line.startswith("data:"):
                            data_lines.append(line[5:].lstrip())
                            continue

                    if data_lines or event_name:
                        data = "\n".join(data_lines)
                        payload: dict[str, object]
                        try:
                            parsed = json.loads(data)
                        except json.JSONDecodeError:
                            parsed = None
                        if isinstance(parsed, dict):
                            directory = parsed.get("directory")
                            inner = parsed.get("payload") if isinstance(parsed.get("payload"), dict) else None
                            if inner and isinstance(inner.get("type"), str):
                                payload = {
                                    "type": inner.get("type"),
                                    "properties": inner.get("properties"),
                                    "directory": directory,
                                    "payload": inner,
                                }
                            else:
                                if "type" not in parsed and event_name:
                                    parsed["type"] = event_name
                                elif "type" not in parsed:
                                    parsed["type"] = "message"
                                if directory is not None and "directory" not in parsed:
                                    parsed["directory"] = directory
                                payload = parsed
                        else:
                            payload = {
                                "type": event_name or "message",
                                "properties": {"data": data},
                            }
                        text = json.dumps(payload, ensure_ascii=True)
                        yield f"event: message\ndata: {text}\n\n".encode("utf-8")
            except Exception as exc:
                logger.warning("opencode event stream error (retry in %.1fs): %s", backoff, exc)
                payload = {
                    "type": "opencode.error",
                    "properties": {"message": str(exc)},
                }
                text = json.dumps(payload, ensure_ascii=True)
                yield f"event: message\ndata: {text}\n\n".encode("utf-8")
                time.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
                continue

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/api/tasks/{task_id}")
def get_task(task_id: str) -> dict:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(404, "task not found")
    return task


def _clear_blocked_artifacts(
    task_id: str,
    blocked_reason: str | None,
    blocked_phase: str | None,
) -> list[str]:
    """Remove artifacts that keep a task stuck in a blocked state."""
    cleared: list[str] = []
    artifacts = state_machine.load_artifacts(task_id)

    phase_map = {
        "implement": artifacts.implement,
        "review": artifacts.review,
        "patch": artifacts.patch,
        "qa": artifacts.qa,
        "docs": artifacts.docs,
        "integrate": artifacts.integrate,
        "mediate": artifacts.integrate,
    }

    def _clear(result, label: str) -> None:
        if not result or not result.exists:
            return
        try:
            result.path.unlink()
            cleared.append(label)
        except Exception as exc:
            logger.warning("Failed to clear %s artifact for %s: %s", label, task_id, exc)

    target_phase = (blocked_phase or "").strip().lower()
    if target_phase in phase_map:
        # If the task was blocked in a specific phase, we must clear that phase's artifact
        # to ensure the scheduler sees it as incomplete and runs it again.
        normalized_phase = "integrate" if target_phase == "mediate" else target_phase
        _clear(phase_map[target_phase], normalized_phase)
        return cleared

    if blocked_reason:
        lowered = blocked_reason.lower()
        if "implement" in lowered and "blocked" in lowered:
            _clear(artifacts.implement, "implement")
        if "patch" in lowered and "blocked" in lowered:
            _clear(artifacts.patch, "patch")
        if "docs" in lowered and "blocked" in lowered:
            _clear(artifacts.docs, "docs")
        if "qa failed" in lowered:
            _clear(artifacts.qa, "qa")
        if "blocked" in lowered and ("integrate" in lowered or "mediate" in lowered or "mediation" in lowered):
            _clear(artifacts.integrate, "integrate")

    return cleared


@app.post("/api/tasks/{task_id}/retry")
def retry_task(task_id: str) -> dict:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(404, "task not found")
    blocked_reason = task.get("blocked_reason") if isinstance(task, dict) else None
    blocked_phase = task.get("blocked_phase") if isinstance(task, dict) else None
    cleared_artifacts = _clear_blocked_artifacts(task_id, blocked_reason, blocked_phase)
    store.update_status(task_id, "pending", blocked_reason=None, blocked_phase=None, retry_at=None)
    store.add_log_event("info", "task.retry_requested", task_id, step="scheduler")
    if cleared_artifacts:
        store.add_log_event(
            "info",
            "task.retry.cleared_artifacts",
            task_id,
            step="scheduler",
            artifacts=cleared_artifacts,
        )
    return {"status": "retrying"}


@app.get("/api/metrics")
def get_performance_metrics(
    task_id: str | None = Query(None),
    phase: str | None = Query(None),
    agent_name: str | None = Query(None),
    limit: int = Query(200, ge=1, le=10000),
) -> dict:
    """
    Get performance metrics from agent logs.

    Query parameters:
    - task_id: Filter by task ID
    - phase: Filter by phase
    - agent_name: Filter by agent name
    - limit: Number of recent logs to include (default: 200, max: 10000)
    """
    logs = store.list_agent_logs(limit=limit)

    if task_id:
        logs = [log for log in logs if log.get("task_id") == task_id]
    if phase:
        normalized_phase = phase.strip().lower()
        if normalized_phase == "mediate":
            normalized_phase = "integrate"
        logs = [log for log in logs if log.get("phase") == normalized_phase]
    if agent_name:
        logs = [log for log in logs if log.get("agent_name") == agent_name]

    performance_metrics = calculate_performance_metrics(logs)
    agent_metrics = calculate_agent_metrics(logs)

    return {
        "performance": format_metrics_summary(performance_metrics),
        "by_agent": [
            {
                "agent_name": metrics.agent_name,
                "total_requests": metrics.total_requests,
                "successful_requests": metrics.successful_requests,
                "avg_duration_ms": round(metrics.avg_duration_ms, 2),
                "avg_tokens_in": round(metrics.avg_tokens_in, 2),
                "avg_tokens_out": round(metrics.avg_tokens_out, 2),
            }
            for metrics in agent_metrics.values()
        ],
        "filters_applied": {
            "task_id": task_id,
            "phase": phase,
            "agent_name": agent_name,
        },
    }


@app.get("/api/metrics/phases")
def get_phase_metrics(
    task_id: str | None = Query(None),
) -> dict:
    """
    Get metrics per phase from task runs.

    Query parameters:
    - task_id: Filter by task ID (optional)
    """
    task_runs = store.list_active_runs()

    if task_id:
        task_runs = [run for run in task_runs if run.get("task_id") == task_id]

    phase_metrics = calculate_phase_metrics(task_runs)

    return {
        "by_phase": [
            {
                "phase": metrics.phase,
                "total_attempts": metrics.total_attempts,
                "successful_attempts": metrics.successful_attempts,
                "failed_attempts": metrics.failed_attempts,
                "retried_attempts": metrics.retried_attempts,
                "avg_duration_ms": round(metrics.avg_duration_ms, 2),
            }
            for metrics in phase_metrics.values()
        ],
        "filters_applied": {
            "task_id": task_id,
        },
    }

@app.post("/api/logs/retention/apply")
def apply_log_retention(days_to_keep: int = Query(30, ge=1, le=365)) -> dict:
    """
    Apply log retention policy by deleting logs older than specified days.

    Query parameters:
    - days_to_keep: Number of days to retain logs for (default: 30, min: 1, max: 365)
    """
    result = store.delete_old_logs(days_to_keep=days_to_keep)
    store.add_log_event(
        "info",
        "logs.retention.applied",
        None,
        step="admin",
        days_kept=days_to_keep,
        system_logs_deleted=result["system_logs_deleted"],
        agent_logs_deleted=result["agent_logs_deleted"],
    )
    return result


@app.get("/api/logs/retention/stats")
def get_retention_stats() -> dict:
    """
    Get statistics about log retention and age distribution.
    """
    stats = store.get_retention_stats()
    return stats


project_handler = ProjectHandler()


class RegisterProjectRequest(BaseModel):
    path: str
    name: str | None = None
    opencode_port: int = 4096
    orchestrator_port: int = 8000
    web_port: int = 5173


class SetActiveProjectRequest(BaseModel):
    name: str


class DiscoverProjectsRequest(BaseModel):
    paths: list[str] = []


@app.get("/api/projects")
def list_projects() -> dict:
    """
    List all registered projects.
    """
    return {"projects": project_handler.list_projects()}


@app.get("/api/projects/active")
def get_active_project() -> dict:
    """
    Get the currently active project.
    """
    active = project_handler.get_active_project()
    return {"active": active}


@app.post("/api/projects/register")
def register_project(req: RegisterProjectRequest) -> dict:
    """
    Register a new project.
    """
    try:
        project = project_handler.register_project(
            path=req.path,
            name=req.name,
            opencode_port=req.opencode_port,
            orchestrator_port=req.orchestrator_port,
            web_port=req.web_port,
        )
        return {
            "status": "registered",
            "project": {
                "name": project.name,
                "path": project.path,
                "opencode_port": project.opencode_port,
                "orchestrator_port": project.orchestrator_port,
                "web_port": project.web_port,
            },
        }
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/unregister/{name}")
def unregister_project(name: str) -> dict:
    """
    Unregister a project.
    """
    if project_handler.unregister_project(name):
        return {"status": "unregistered", "name": name}
    raise HTTPException(404, f"Project not found: {name}")


@app.post("/api/projects/active")
def set_active_project(req: SetActiveProjectRequest) -> dict:
    """
    Set the active project.
    """
    if project_handler.set_active_project(req.name):
        project_handler.update_last_opened(req.name)
        return {"status": "active", "name": req.name}
    raise HTTPException(404, f"Project not found: {req.name}")


@app.post("/api/projects/discover")
def discover_projects(req: DiscoverProjectsRequest) -> dict:
    """
    Discover Orchestra projects in the specified paths.
    """
    default_paths = [str(Path.home()), "/workspace", "/Users"]
    search_paths = req.paths if req.paths else default_paths
    discovered = project_handler.discover_projects(search_paths)
    return {"discovered": discovered}


@app.get("/api/projects/{name}/ports")
def get_project_ports(name: str) -> dict:
    """
    Get port configuration for a project.
    """
    ports = project_handler.get_project_ports(name)
    if ports:
        return {"name": name, "ports": ports}
    raise HTTPException(404, f"Project not found: {name}")


@app.get("/api/projects/check/{path:path}")
def check_project(path: str) -> dict:
    """
    Check if a path is an Orchestra project.
    """
    is_project = project_handler.is_orchestra_project(path)
    return {"path": path, "is_orchestra_project": is_project}
