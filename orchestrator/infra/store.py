"""SQLite-backed state for tasks and runs."""
import json
import sqlite3
import contextlib
from datetime import datetime
from pathlib import Path
from typing import Any, Generator

from .event_bus import EventBus


UNSET = object()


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
                    source TEXT NOT NULL,
                    message TEXT NOT NULL
                );
                """
            )
            self._ensure_task_columns(conn)
            self._ensure_indexes(conn)

    def _ensure_indexes(self, conn: sqlite3.Connection) -> None:
        indexes = [
            ("idx_task_status", "tasks", "status"),
            ("idx_task_runs_status", "task_runs", "status"),
            ("idx_task_runs_task_id", "task_runs", "task_id"),
            ("idx_logs_task_id", "logs", "task_id"),
            ("idx_agent_logs_task_id", "agent_logs", "task_id"),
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
        if "retry_at" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN retry_at DATETIME")

    def upsert_task(self, task_id: str, status: str, payload: dict, depends_on: list[str]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO tasks (id, status, payload, depends_on, blocked_reason, retry_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    payload=excluded.payload,
                    depends_on=excluded.depends_on,
                    blocked_reason=excluded.blocked_reason,
                    retry_at=excluded.retry_at;
                """
            , (task_id, status, json.dumps(payload), json.dumps(depends_on), None, None))
        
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
            rows = conn.execute(
                "SELECT id, status, payload, depends_on, blocked_reason, retry_at FROM tasks"
            ).fetchall()
        tasks = []
        for r in rows:
            task_id = r[0]
            active = self.get_active_run(task_id)
            tasks.append(
                {
                    "id": task_id,
                    "status": r[1],
                    "payload": json.loads(r[2]),
                    "depends_on": json.loads(r[3]),
                    "blocked_reason": r[4],
                    "retry_at": r[5],
                    "current_phase": active.get("phase") if active else None,
                    "current_phase_status": active.get("status") if active else None,
                }
            )
        return tasks

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT id, status, payload, depends_on, blocked_reason, retry_at FROM tasks WHERE id = ?",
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
            "retry_at": row[5],
        }

    def update_status(
        self,
        task_id: str,
        status: str,
        blocked_reason: str | None | object = UNSET,
        retry_at: str | None | object = UNSET,
    ) -> None:
        set_reason = blocked_reason is not UNSET
        set_retry = retry_at is not UNSET
        if not set_reason and not set_retry:
            with self._conn() as conn:
                conn.execute(
                    "UPDATE tasks SET status = ? WHERE id = ?",
                    (status, task_id),
                )
        else:
            blocked_value = None if blocked_reason is None else blocked_reason
            retry_value = None if retry_at is None else retry_at
            with self._conn() as conn:
                conn.execute(
                    "UPDATE tasks SET status = ?, blocked_reason = ?, retry_at = ? WHERE id = ?",
                    (status, blocked_value, retry_value, task_id),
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

    def add_log(self, level: str, message: str, task_id: str | None = None) -> None:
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

    def add_log_event(self, level: str, event: str, task_id: str | None = None, **fields: Any) -> None:
        payload: dict[str, Any] = {"event": event, **fields}
        if task_id and "task_id" not in payload:
            payload["task_id"] = task_id
        message = json.dumps(payload, ensure_ascii=True, sort_keys=True)
        self.add_log(level, message, task_id)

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

    def add_agent_log(self, source: str, message: str, task_id: str | None = None) -> None:
        ts = datetime.now().astimezone().isoformat(timespec="seconds")
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO agent_logs (ts, task_id, source, message) VALUES (?, ?, ?, ?)",
                (ts, task_id, source, message),
            )
            log_id = cur.lastrowid
        if self.log_dir:
            log_line = f"{ts} {source.upper()} {task_id or '-'} {message}\n"
            log_file = self.log_dir / "agent.log"
            with log_file.open("a", encoding="utf-8") as f:
                f.write(log_line)
        
        if self.event_bus:
            self.event_bus.publish("agent_log_added", {
                "id": log_id,
                "ts": ts,
                "task_id": task_id,
                "source": source,
                "message": message
            })

    def list_agent_logs(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, ts, task_id, source, message FROM agent_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": r[0],
                "ts": r[1],
                "task_id": r[2],
                "source": r[3],
                "message": r[4],
            }
            for r in rows
        ]

    def reset(self) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM tasks;")
            conn.execute("DELETE FROM task_runs;")
            conn.execute("DELETE FROM logs;")
            conn.execute("DELETE FROM agent_logs;")
        if self.event_bus:
            self.event_bus.publish("reset", {"tasks_cleared": True})

    def clear_logs(self) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM logs;")
            conn.execute("DELETE FROM agent_logs;")
        if self.event_bus:
            self.event_bus.publish("logs_cleared", {})
