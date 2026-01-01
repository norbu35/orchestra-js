#!/usr/bin/env python3
"""Minimal FastAPI control plane for the Python orchestrator."""
import asyncio
import json
import logging
import logging.handlers
import sys
import time
import urllib.request
from pathlib import Path
from typing import Iterator

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from infra.config import load_config  # noqa: E402
from infra.opencode_adapter import OpencodeAdapter  # noqa: E402
from engine.scheduler import Scheduler  # noqa: E402
from engine.worktrees import WorktreeConfig, WorktreeManager  # noqa: E402
from engine.state_machine import StateMachine  # noqa: E402
from infra.store import Store  # noqa: E402
from infra.event_bus import EventBus  # noqa: E402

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
)
scheduler = Scheduler(
    store,
    PLAN_PATH,
    opencode_client,
    state_machine,
    MAX_CONCURRENCY,
    config.max_phase_attempts,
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
    store.init_db()
    logger.info("orchestrator startup plan_path=%s db=%s log_dir=%s", PLAN_PATH, DB_PATH, LOG_DIR)
    worktree_manager.initialize()
    
    async def heartbeat_loop():
        while True:
            await asyncio.sleep(5)
            event_bus.emit_heartbeat()

    asyncio.create_task(heartbeat_loop())


@app.middleware("http")
async def log_requests(request, call_next):  # type: ignore[no-untyped-def]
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
    return {"status": state, "running": scheduler.running, "paused": scheduler.paused}


@app.post("/api/plan/load")
def load_plan() -> dict:
    try:
        scheduler.load_plan_into_store()
    except FileNotFoundError as exc:
        raise HTTPException(404, f"plan file not found: {exc.filename}") from exc
    except Exception as exc:
        raise HTTPException(400, f"failed to load plan: {exc}") from exc
    return {"status": "loaded"}


@app.post("/api/run")
async def run(req: RunRequest | None = None) -> dict:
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
                logger.exception("opencode event stream error")
                payload = {
                    "type": "opencode.error",
                    "properties": {"message": str(exc)},
                }
                text = json.dumps(payload, ensure_ascii=True)
                yield f"event: message\ndata: {text}\n\n".encode("utf-8")
                time.sleep(5)
                continue

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/api/tasks/{task_id}")
def get_task(task_id: str) -> dict:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(404, "task not found")
    return task


@app.post("/api/tasks/{task_id}/retry")
def retry_task(task_id: str) -> dict:
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(404, "task not found")
    store.update_status(task_id, "pending", blocked_reason=None, retry_at=None)
    store.add_log_event("info", "task.retry_requested", task_id, step="scheduler")
    return {"status": "retrying"}
