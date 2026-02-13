"""SQLite-backed state for tasks and runs."""
import json
import sqlite3
import contextlib
from datetime import datetime
from pathlib import Path
from typing import Any, Generator

from .event_bus import EventBus
# from .event_deduplication import get_deduplicator, check_and_log_event  # Temporarily disabled due to import issues


UNSET = object()


def generate_correlation_id(task_id: str, phase: str | None = None, attempt: int | None = None) -> str:
    """Generate a unique correlation ID for tracing."""
    parts = [task_id]
    if phase:
        parts.append(phase)
    if attempt is not None:
        parts.append(str(attempt))
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")[:-3]
    parts.append(timestamp)
    return "-".join(parts)


class Store:
    def __init__(self, path: str, log_dir: str | None = None, event_bus: EventBus | None = None) -> None:
        self.path = path
        self.log_dir = Path(log_dir) if log_dir else None
        self.event_bus = event_bus
        if self.log_dir:
            self.log_dir.mkdir(parents=True, exist_ok=True)

    @contextlib.contextmanager
    def _conn(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(self.path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def init_db(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    depends_on TEXT NOT NULL,
                    blocked_reason TEXT,
                    blocked_phase TEXT,
                    retry_at DATETIME
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    attempt INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    started_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    completed_at DATETIME,
                    artifact_path TEXT,
                    error TEXT
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts DATETIME DEFAULT CURRENT_TIMESTAMP,
                    task_id TEXT,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts DATETIME DEFAULT CURRENT_TIMESTAMP,
                    task_id TEXT,
                    phase TEXT,
                    agent_name TEXT,
                    model_provider TEXT,
                    model_id TEXT,
                    source TEXT NOT NULL,
                    prompt_summary TEXT,
                    message TEXT NOT NULL,
                    opencode_session_id TEXT,
                    correlation_id TEXT,
                    error_type TEXT,
                    error_category TEXT,
                    retryable INTEGER DEFAULT 0,
                    tokens_in INTEGER,
                    tokens_out INTEGER,
                    duration_ms INTEGER,
                    attempt INTEGER,
                    is_timeout INTEGER DEFAULT 0
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS message_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts DATETIME DEFAULT CURRENT_TIMESTAMP,
                    task_id TEXT,
                    session_id TEXT,
                    message_id TEXT,
                    role TEXT,
                    agent_name TEXT,
                    content TEXT,
                    message_type TEXT,
                    done INTEGER DEFAULT 0,
                    correlation_id TEXT
                );
                """
            )
            self._ensure_task_columns(conn)
            self._ensure_agent_log_columns(conn)
            self._ensure_message_columns(conn)
            self._ensure_indexes(conn)

    def _ensure_indexes(self, conn: sqlite3.Connection) -> None:
        indexes = [
            ("idx_task_status", "tasks", "status"),
            ("idx_task_runs_status", "task_runs", "status"),
            ("idx_task_runs_task_id", "task_runs", "task_id"),
            ("idx_logs_task_id", "logs", "task_id"),
            ("idx_agent_logs_task_id", "agent_logs", "task_id"),
            ("idx_agent_logs_correlation", "agent_logs", "correlation_id"),
        ]
        for idx_name, table, column in indexes:
            try:
                conn.execute(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table}({column})")
            except sqlite3.OperationalError:
                pass

    def _ensure_task_columns(self, conn: sqlite3.Connection) -> None:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()}
        if "blocked_reason" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN blocked_reason TEXT")
        if "blocked_phase" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN blocked_phase TEXT")
        if "retry_at" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN retry_at DATETIME")

    def _ensure_agent_log_columns(self, conn: sqlite3.Connection) -> None:
        """Add new columns to agent_logs table if they don't exist."""
        columns = {row[1] for row in conn.execute("PRAGMA table_info(agent_logs)").fetchall()}
        new_columns = [
            ("phase", "TEXT"),
            ("agent_name", "TEXT"),
            ("model_provider", "TEXT"),
            ("model_id", "TEXT"),
            ("prompt_summary", "TEXT"),
            ("opencode_session_id", "TEXT"),
            ("correlation_id", "TEXT"),
            ("error_type", "TEXT"),
            ("error_category", "TEXT"),
            ("retryable", "INTEGER DEFAULT 0"),
            ("tokens_in", "INTEGER"),
            ("tokens_out", "INTEGER"),
            ("duration_ms", "INTEGER"),
            ("attempt", "INTEGER"),
            ("is_timeout", "INTEGER DEFAULT 0"),
        ]
        for col_name, col_type in new_columns:
            if col_name not in columns:
                try:
                    conn.execute(f"ALTER TABLE agent_logs ADD COLUMN {col_name} {col_type}")
                except sqlite3.OperationalError:
                    pass

    def _ensure_message_columns(self, conn: sqlite3.Connection) -> None:
        """Ensure message_events table has all required columns."""
        try:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(message_events)").fetchall()}
        except sqlite3.OperationalError:
            return
        new_columns = [
            ("task_id", "TEXT"),
            ("session_id", "TEXT"),
            ("message_id", "TEXT"),
            ("role", "TEXT"),
            ("agent_name", "TEXT"),
            ("content", "TEXT"),
            ("message_type", "TEXT"),
            ("done", "INTEGER DEFAULT 0"),
            ("correlation_id", "TEXT"),
        ]
        for col_name, col_type in new_columns:
            if col_name not in columns:
                try:
                    conn.execute(f"ALTER TABLE message_events ADD COLUMN {col_name} {col_type}")
                except sqlite3.OperationalError:
                    pass

    def upsert_task(self, task_id: str, status: str, payload: dict, depends_on: list[str]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO tasks (id, status, payload, depends_on, blocked_reason, blocked_phase, retry_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    payload=excluded.payload,
                    depends_on=excluded.depends_on,
                    blocked_reason=excluded.blocked_reason,
                    blocked_phase=excluded.blocked_phase,
                    retry_at=excluded.retry_at;
                """
            , (task_id, status, json.dumps(payload), json.dumps(depends_on), None, None, None))
        
        if self.event_bus:
            # Fetch the updated task to broadcast
            task = self.get_task(task_id)
            if task:
                active = self.get_active_run(task_id)
                task["current_phase"] = active.get("phase") if active else None
                task["current_phase_status"] = active.get("status") if active else None
                self.event_bus.publish("task_updated", task)

    def archive_tasks_not_in(self, task_ids: list[str]) -> None:
        with self._conn() as conn:
            if task_ids:
                placeholders = ",".join(["?"] * len(task_ids))
                conn.execute(
                    f"UPDATE tasks SET status = 'archived' WHERE id NOT IN ({placeholders})",
                    task_ids,
                )
                conn.execute(
                    f"""
                    UPDATE task_runs
                    SET status = 'archived', completed_at = CURRENT_TIMESTAMP
                    WHERE status = 'in_progress' AND task_id NOT IN ({placeholders})
                    """,
                    task_ids,
                )
            else:
                conn.execute("UPDATE tasks SET status = 'archived'")
                conn.execute(
                    """
                    UPDATE task_runs
                    SET status = 'archived', completed_at = CURRENT_TIMESTAMP
                    WHERE status = 'in_progress'
                    """
                )
        if self.event_bus:
             # Ideally we broadcast all archived tasks, but a full refresh might be easier for the client
             # For now, let's just emit a generic event or we can rely on list_tasks refresh
             pass

    def list_tasks(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            task_rows = conn.execute(
                "SELECT id, status, payload, depends_on, blocked_reason, blocked_phase, retry_at FROM tasks"
            ).fetchall()
            run_rows = conn.execute(
                """
                SELECT id, task_id, phase, attempt, status, artifact_path
                FROM task_runs
                WHERE status = 'in_progress'
                ORDER BY id DESC
                """
            ).fetchall()

        active_by_task: dict[str, dict[str, Any]] = {}
        for run in run_rows:
            task_id = run[1]
            if task_id in active_by_task:
                continue
            active_by_task[task_id] = {
                "id": run[0],
                "task_id": run[1],
                "phase": run[2],
                "attempt": run[3],
                "status": run[4],
                "artifact_path": run[5],
            }

        tasks: list[dict[str, Any]] = []
        for row in task_rows:
            task_id = row[0]
            active = active_by_task.get(task_id)
            tasks.append(
                {
                    "id": task_id,
                    "status": row[1],
                    "payload": json.loads(row[2]),
                    "depends_on": json.loads(row[3]),
                    "blocked_reason": row[4],
                    "blocked_phase": row[5],
                    "retry_at": row[6],
                    "current_phase": active.get("phase") if active else None,
                    "current_phase_status": active.get("status") if active else None,
                }
            )
        return tasks

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT id, status, payload, depends_on, blocked_reason, blocked_phase, retry_at FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "status": row[1],
            "payload": json.loads(row[2]),
            "depends_on": json.loads(row[3]),
            "blocked_reason": row[4],
            "blocked_phase": row[5],
            "retry_at": row[6],
        }

    def update_status(
        self,
        task_id: str,
        status: str,
        blocked_reason: str | None | object = UNSET,
        blocked_phase: str | None | object = UNSET,
        retry_at: str | None | object = UNSET,
    ) -> None:
        set_reason = blocked_reason is not UNSET
        set_phase = blocked_phase is not UNSET
        set_retry = retry_at is not UNSET
        if not set_reason and not set_retry and not set_phase:
            with self._conn() as conn:
                conn.execute(
                    "UPDATE tasks SET status = ? WHERE id = ?",
                    (status, task_id),
                )
        else:
            updates = ["status = ?"]
            params: list[object] = [status]
            if set_reason:
                updates.append("blocked_reason = ?")
                params.append(None if blocked_reason is None else blocked_reason)
            if set_phase:
                updates.append("blocked_phase = ?")
                params.append(None if blocked_phase is None else blocked_phase)
            if set_retry:
                updates.append("retry_at = ?")
                params.append(None if retry_at is None else retry_at)
            params.append(task_id)
            with self._conn() as conn:
                conn.execute(
                    f"UPDATE tasks SET {', '.join(updates)} WHERE id = ?",
                    params,
                )
        
        if self.event_bus:
            task = self.get_task(task_id)
            if task:
                active = self.get_active_run(task_id)
                task["current_phase"] = active.get("phase") if active else None
                task["current_phase_status"] = active.get("status") if active else None
                self.event_bus.publish("task_updated", task)

    def create_task_run(
        self,
        task_id: str,
        phase: str,
        attempt: int,
        status: str,
        artifact_path: str | None = None,
    ) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO task_runs (task_id, phase, attempt, status, artifact_path)
                VALUES (?, ?, ?, ?, ?)
                """,
                (task_id, phase, attempt, status, artifact_path),
            )
            return int(cur.lastrowid)

    def update_task_run_status(
        self,
        run_id: int,
        status: str,
        artifact_path: str | None = None,
        error: str | None = None,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE task_runs
                SET status = ?, completed_at = CURRENT_TIMESTAMP, artifact_path = ?, error = ?
                WHERE id = ?
                """,
                (status, artifact_path, error, run_id),
            )
        # We should probably emit task update here too since current_phase_status might change
        # But for now let's rely on explicit status updates or the loop triggering it.
        # Actually, the frontend uses active_task_cards which depends on current_phase_status.
        # The scheduler updates task status often, but run status updates are also important.
        # Ideally we'd map run_id back to task_id to emit event.
        if self.event_bus:
             with self._conn() as conn:
                 row = conn.execute("SELECT task_id FROM task_runs WHERE id = ?", (run_id,)).fetchone()
                 if row:
                     task_id = row[0]
                     task = self.get_task(task_id)
                     if task:
                        active = self.get_active_run(task_id)
                        task["current_phase"] = active.get("phase") if active else None
                        task["current_phase_status"] = active.get("status") if active else None
                        self.event_bus.publish("task_updated", task)


    def get_active_run(self, task_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT id, phase, attempt, status, artifact_path
                FROM task_runs
                WHERE task_id = ? AND status = 'in_progress'
                ORDER BY id DESC
                LIMIT 1
                """,
                (task_id,),
            ).fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "phase": row[1],
            "attempt": row[2],
            "status": row[3],
            "artifact_path": row[4],
        }

    def list_active_runs(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT id, task_id, phase, attempt, status, artifact_path
                FROM task_runs
                WHERE status = 'in_progress'
                """
            ).fetchall()
        return [
            {
                "id": r[0],
                "task_id": r[1],
                "phase": r[2],
                "attempt": r[3],
                "status": r[4],
                "artifact_path": r[5],
            }
            for r in rows
        ]

    def get_latest_run(self, task_id: str, phase: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT id, phase, attempt, status, artifact_path, error, started_at, completed_at
                FROM task_runs
                WHERE task_id = ? AND phase = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (task_id, phase),
            ).fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "phase": row[1],
            "attempt": row[2],
            "status": row[3],
            "artifact_path": row[4],
            "error": row[5],
            "started_at": row[6],
            "completed_at": row[7],
        }

    def list_in_progress(self) -> list[str]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id FROM tasks WHERE status = 'in_progress'"
            ).fetchall()
        return [r[0] for r in rows]

    def mark_in_progress_blocked(self, reason: str | None = None) -> None:
        with self._conn() as conn:
            rows = conn.execute("SELECT id FROM tasks WHERE status = 'in_progress'").fetchall()
            ids = [r[0] for r in rows]

            conn.execute(
                "UPDATE tasks SET status = 'blocked', blocked_reason = ?, retry_at = NULL WHERE status = 'in_progress'",
                (reason,),
            )
            conn.execute(
                "UPDATE task_runs SET status = 'blocked', completed_at = CURRENT_TIMESTAMP WHERE status = 'in_progress'"
            )

        if self.event_bus and ids:
            for task_id in ids:
                task = self.get_task(task_id)
                if task:
                    task["current_phase"] = None
                    task["current_phase_status"] = None
                    self.event_bus.publish("task_updated", task)

    def mark_in_progress_stopped(self, reason: str | None = None) -> None:
        with self._conn() as conn:
            # Identify tasks to update: both those marked in_progress AND those with active runs
            rows_tasks = conn.execute("SELECT id FROM tasks WHERE status = 'in_progress'").fetchall()
            ids = set(r[0] for r in rows_tasks)
            
            rows_runs = conn.execute("SELECT task_id FROM task_runs WHERE status = 'in_progress'").fetchall()
            ids.update(r[0] for r in rows_runs)

            conn.execute(
                "UPDATE tasks SET status = 'stopped', blocked_reason = ?, retry_at = NULL WHERE status = 'in_progress'",
                (reason,),
            )
            conn.execute(
                """
                UPDATE task_runs
                SET status = 'stopped', completed_at = CURRENT_TIMESTAMP, error = ?
                WHERE status = 'in_progress'
                """,
                (reason,),
            )
        
        if self.event_bus and ids:
            for task_id in ids:
                task = self.get_task(task_id)
                if task:
                    task["current_phase"] = None
                    task["current_phase_status"] = None
                    self.event_bus.publish("task_updated", task)

    def schedule_retry(self, task_id: str, retry_at: str, reason: str | None) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE tasks SET status = 'retry_scheduled', blocked_reason = ?, retry_at = ? WHERE id = ?",
                (reason, retry_at, task_id),
            )
        if self.event_bus:
            task = self.get_task(task_id)
            if task:
                 # retry scheduled implies no active run
                task["current_phase"] = None
                task["current_phase_status"] = None
                self.event_bus.publish("task_updated", task)

    def clear_retry(self, task_id: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE tasks SET blocked_reason = NULL, retry_at = NULL WHERE id = ?",
                (task_id,),
            )
        if self.event_bus:
            task = self.get_task(task_id)
            if task:
                active = self.get_active_run(task_id)
                task["current_phase"] = active.get("phase") if active else None
                task["current_phase_status"] = active.get("status") if active else None
                self.event_bus.publish("task_updated", task)

    def add_log(self, level: str, message: str, task_id: str | None = None) -> int:
        ts = datetime.now().astimezone().isoformat(timespec="seconds")
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO logs (ts, task_id, level, message) VALUES (?, ?, ?, ?)",
                (ts, task_id, level, message),
            )
            log_id = cur.lastrowid
        if self.log_dir:
            log_line = f"{ts} {level.upper()} {task_id or '-'} {message}\n"
            log_file = self.log_dir / "orchestrator.log"
            with log_file.open("a", encoding="utf-8") as f:
                f.write(log_line)
        
        if self.event_bus:
            self.event_bus.publish("log_added", {
                "id": log_id,
                "ts": ts,
                "task_id": task_id,
                "level": level,
                "message": message
            })
        return int(log_id)

    def add_log_event(self, level: str, event: str, task_id: str | None = None, **fields: Any) -> int:
        payload: dict[str, Any] = {"event": event, **fields}
        if task_id and "task_id" not in payload:
            payload["task_id"] = task_id
        message = json.dumps(payload, ensure_ascii=True, sort_keys=True)
        return self.add_log(level, message, task_id)

    def list_logs(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, ts, task_id, level, message FROM logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": r[0],
                "ts": r[1],
                "task_id": r[2],
                "level": r[3],
                "message": r[4],
            }
            for r in rows
        ]

    def add_agent_log(
        self,
        source: str,
        message: str,
        task_id: str | None = None,
        phase: str | None = None,
        agent_name: str | None = None,
        model_provider: str | None = None,
        model_id: str | None = None,
        prompt_summary: str | None = None,
        opencode_session_id: str | None = None,
        correlation_id: str | None = None,
        error_type: str | None = None,
        error_category: str | None = None,
        retryable: bool | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        duration_ms: int | None = None,
        attempt: int | None = None,
        is_timeout: bool = False,
    ) -> None:
        ts = datetime.now().astimezone().isoformat(timespec="seconds")
        retryable_int = 1 if retryable else 0
        tokens_in_val = tokens_in if tokens_in is not None else None
        tokens_out_val = tokens_out if tokens_out is not None else None
        duration_ms_val = duration_ms if duration_ms is not None else None
        attempt_val = attempt if attempt is not None else None

        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO agent_logs (
                    ts, task_id, phase, agent_name, model_provider, model_id,
                    source, prompt_summary, message, opencode_session_id,
                    correlation_id, error_type, error_category, retryable,
                    tokens_in, tokens_out, duration_ms, attempt, is_timeout
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts, task_id, phase, agent_name, model_provider, model_id,
                    source, prompt_summary, message, opencode_session_id,
                    correlation_id, error_type, error_category,
                    retryable_int, tokens_in_val, tokens_out_val, duration_ms_val, attempt_val,
                    1 if is_timeout else 0,
                ),
            )
            log_id = cur.lastrowid
        if self.log_dir:
            log_line = f"{ts} {source.upper()} {task_id or '-'} {phase or '-'} {agent_name or '-'} {message}\n"
            log_file = self.log_dir / "agent.log"
            with log_file.open("a", encoding="utf-8") as f:
                f.write(log_line)

        if self.event_bus:
            self.event_bus.publish("agent_log_added", {
                "id": log_id,
                "ts": ts,
                "task_id": task_id,
                "phase": phase,
                "agent_name": agent_name,
                "model_provider": model_provider,
                "model_id": model_id,
                "source": source,
                "prompt_summary": prompt_summary,
                "message": message,
                "opencode_session_id": opencode_session_id,
                "correlation_id": correlation_id,
                "error_type": error_type,
                "error_category": error_category,
                "retryable": retryable,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "duration_ms": duration_ms,
                "attempt": attempt,
                "is_timeout": is_timeout,
            })

    def list_agent_logs(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT id, ts, task_id, phase, agent_name, model_provider, model_id,
                       source, prompt_summary, message, opencode_session_id, correlation_id,
                       error_type, error_category, retryable, tokens_in, tokens_out,
                       duration_ms, attempt, is_timeout
                FROM agent_logs ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        result = []
        for r in rows:
            result.append({
                "id": r[0],
                "ts": r[1],
                "task_id": r[2],
                "phase": r[3],
                "agent_name": r[4],
                "model_provider": r[5],
                "model_id": r[6],
                "source": r[7],
                "prompt_summary": r[8],
                "message": r[9],
                "opencode_session_id": r[10],
                "correlation_id": r[11],
                "error_type": r[12],
                "error_category": r[13],
                "retryable": bool(r[14]) if r[14] is not None else False,
                "tokens_in": r[15],
                "tokens_out": r[16],
                "duration_ms": r[17],
                "attempt": r[18],
                "is_timeout": bool(r[19]) if r[19] is not None else False,
            })
        return result

    def add_message_event(
        self,
        task_id: str | None = None,
        session_id: str | None = None,
        message_id: str | None = None,
        role: str | None = None,
        agent_name: str | None = None,
        content: str | None = None,
        message_type: str | None = None,
        done: bool = False,
        correlation_id: str | None = None,
    ) -> int:
        ts = datetime.now().astimezone().isoformat(timespec="seconds")
        done_int = 1 if done else 0
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO message_events (
                    ts, task_id, session_id, message_id, role, agent_name,
                    content, message_type, done, correlation_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ts, task_id, session_id, message_id, role, agent_name, content, message_type, done_int, correlation_id),
            )
            msg_id = cur.lastrowid
        if self.event_bus:
            self.event_bus.publish("message_event_added", {
                "id": msg_id,
                "ts": ts,
                "task_id": task_id,
                "session_id": session_id,
                "message_id": message_id,
                "role": role,
                "agent_name": agent_name,
                "content": content,
                "message_type": message_type,
                "done": done,
                "correlation_id": correlation_id,
            })
        return int(msg_id)

    def list_message_events(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT id, ts, task_id, session_id, message_id, role, agent_name,
                       content, message_type, done, correlation_id
                FROM message_events ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        result = []
        for r in rows:
            result.append({
                "id": r[0],
                "ts": r[1],
                "task_id": r[2],
                "session_id": r[3],
                "message_id": r[4],
                "role": r[5],
                "agent_name": r[6],
                "content": r[7],
                "message_type": r[8],
                "done": bool(r[9]) if r[9] is not None else False,
                "correlation_id": r[10],
            })
        return result

    def reset(self) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM tasks;")
            conn.execute("DELETE FROM task_runs;")
            conn.execute("DELETE FROM logs;")
            conn.execute("DELETE FROM agent_logs;")
            conn.execute("DELETE FROM message_events;")
        if self.event_bus:
            self.event_bus.publish("reset", {"tasks_cleared": True, "messages_cleared": True})

    def delete_old_logs(self, days_to_keep: int = 30) -> dict[str, int]:
        """
        Delete logs older than specified days.

        Args:
            days_to_keep: Number of days to retain logs for (default: 30)

        Returns:
            Dictionary with deletion statistics
        """
        from datetime import datetime, timedelta

        cutoff_date = (datetime.now() - timedelta(days=days_to_keep)).isoformat(timespec="seconds")

        with self._conn() as conn:
            system_deleted = conn.execute(
                "DELETE FROM logs WHERE ts < ?",
                (cutoff_date,),
            ).rowcount
            agent_deleted = conn.execute(
                "DELETE FROM agent_logs WHERE ts < ?",
                (cutoff_date,),
            ).rowcount

        # Also delete from log files
        if self.log_dir:
            log_files = list(self.log_dir.glob("*.log"))
            for log_file in log_files:
                try:
                    log_mtime = datetime.fromtimestamp(log_file.stat().st_mtime)
                    if log_mtime < (datetime.now() - timedelta(days=days_to_keep)):
                        log_file.unlink()
                except (OSError, ValueError):
                    pass

        if self.event_bus:
            self.event_bus.publish("logs.retention_applied", {
                "days_kept": days_to_keep,
                "cutoff_date": cutoff_date,
                "system_logs_deleted": system_deleted,
                "agent_logs_deleted": agent_deleted,
            })

        return {
            "system_logs_deleted": system_deleted,
            "agent_logs_deleted": agent_deleted,
        }

    def get_retention_stats(self) -> dict[str, Any]:
        """
        Get statistics about log retention.

        Returns:
            Dictionary with log counts by age ranges
        """
        from datetime import datetime, timedelta

        now = datetime.now()
        ranges = {
            "last_24h": (now - timedelta(hours=24)).isoformat(timespec="seconds"),
            "last_7d": (now - timedelta(days=7)).isoformat(timespec="seconds"),
            "last_30d": (now - timedelta(days=30)).isoformat(timespec="seconds"),
            "last_90d": (now - timedelta(days=90)).isoformat(timespec="seconds"),
            "older_90d": (now - timedelta(days=90)).isoformat(timespec="seconds"),
        }

        with self._conn() as conn:
            stats = {}
            for range_name, cutoff_date in ranges.items():
                system_count = conn.execute(
                    "SELECT COUNT(*) FROM logs WHERE ts >= ?",
                    (cutoff_date,),
                ).fetchone()[0]
                agent_count = conn.execute(
                    "SELECT COUNT(*) FROM agent_logs WHERE ts >= ?",
                    (cutoff_date,),
                ).fetchone()[0]
                stats[range_name] = {
                    "system_logs": system_count,
                    "agent_logs": agent_count,
                }

            total_system = conn.execute("SELECT COUNT(*) FROM logs").fetchone()[0]
            total_agent = conn.execute("SELECT COUNT(*) FROM agent_logs").fetchone()[0]

        return {
            "total_system_logs": total_system,
            "total_agent_logs": total_agent,
            "by_age_range": stats,
        }

    def clear_logs(self) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM logs;")
            conn.execute("DELETE FROM agent_logs;")
        if self.event_bus:
            self.event_bus.publish("logs_cleared", {})
