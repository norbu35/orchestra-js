"""Event schema definitions for orchestrator logging."""
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from datetime import datetime


class EventLevel(Enum):
    """Standard event severity levels."""
    DEBUG = "debug"
    INFO = "info"
    WARN = "warn"
    ERROR = "error"


class EventDomain(Enum):
    """Event domains for categorizing events."""
    PLAN = "plan"
    TESTS = "tests"
    SCHEDULER = "scheduler"
    TASK = "task"
    PHASE = "phase"


@dataclass
class Event:
    """Standardized event structure."""
    level: str
    event: str
    task_id: str | None = None
    timestamp: str = field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))
    data: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> bool:
        """Validate event structure."""
        if not isinstance(self.level, str):
            return False
        if not isinstance(self.event, str):
            return False
        if self.task_id is not None and not isinstance(self.task_id, str):
            return False
        if not isinstance(self.data, dict):
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        """Convert event to dictionary for logging."""
        result = {
            "event": self.event,
            "ts": self.timestamp,
        }
        if self.task_id:
            result["task_id"] = self.task_id
        result.update(self.data)
        return result


def create_event(level: str, event: str, task_id: str | None = None, **data: Any) -> Event:
    """Factory function to create events."""
    return Event(level=level, event=event, task_id=task_id, data=data)


def validate_event_name(event_name: str) -> bool:
    """Validate that event name follows domain.action.status pattern."""
    parts = event_name.split(".")
    return len(parts) == 3 or len(parts) == 2


# Standard event names for reference
EVENT_NAMES = {
    # Plan events
    "plan.load.started",
    "plan.load.succeeded",
    "plan.load.failed",
    "plan.normalized",
    "plan.normalized.persisted",
    "plan.validation.started",
    "plan.validation.succeeded",
    "plan.validation.failed",
    "plan.repair.started",
    "plan.repair.targeting",
    "plan.repair.llm.request.started",
    "plan.repair.llm.response.received",
    "plan.repair.validation_failed",
    "plan.repair.no_text",
    "plan.repair.no_yaml",
    "plan.repair.invalid_yaml",
    "plan.repair.exhausted",
    "plan.repair.succeeded",
    "plan.repair.failed",

    # Tests events
    "tests.manifest.loaded",
    "tests.manifest.missing",
    "tests.manifest.invalid",

    # Scheduler events
    "scheduler.loop.started",
    "scheduler.loop.stopped",
    "scheduler.paused",
    "scheduler.resumed",
    "scheduler.stop.requested",

    # Task events
    "task.dispatched",
    "task.completed",
    "task.blocked",
    "task.stopped",
    "task.retry_requested",
    "task.retry.cleared_artifacts",

    # Phase events
    "phase.started",
    "phase.completed",
    "phase.failed",
    "phase.retry_scheduled",
    "phase.max_attempts_exceeded",
    "phase.response.timed_out",
    "phase.artifact.invalid",

    # Worktree events
    "worktree.phase.committed",
    "worktree.commit.failed",
    "worktree.commit.skipped",
    "worktree.merge.preflight.succeeded",
    "worktree.merge.preflight.failed",
    "worktree.merge.auto_resolved",
    "worktree.merge.failed",

    # Mediation events
    "mediation.requested",
    "mediation.request.failed",

    # Tool command events
    "tool.command.result",

    # Docs assembly events
    "docs.shared.updated",
    "docs.shared.update.failed",
    "docs.shared.update.skipped",

    # OpenAPI assembly events
    "openapi.assemble.updated",
    "openapi.assemble.failed",
    "openapi.assemble.skipped",

    # Config assembly events
    "config.assemble.updated",
    "config.assemble.failed",
    "config.assemble.skipped",

    # System preflight events
    "system.preflight.blocked",
    "system.preflight.warning",
    "system.preflight.cleared",
}
