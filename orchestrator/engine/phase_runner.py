from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from engine.artifacts import artifact_path
from infra.llm_client import LLMClient
from engine.prompt_builder import PromptBuilder
from engine.state_machine import Phase, StateMachine
from infra.store import Store

logger = logging.getLogger("orchestrator.phase")


class PhaseRunner:
    def __init__(
        self,
        store: Store,
        opencode_client: LLMClient,
        state_machine: StateMachine,
        prompt_builder: PromptBuilder,
        max_phase_attempts: int,
    ) -> None:
        self.store = store
        self.opencode = opencode_client
        self.state_machine = state_machine
        self.prompt_builder = prompt_builder
        self.max_phase_attempts = max_phase_attempts
        self.tests_manifest: dict[str, Any] | None = None

    def update_tests_manifest(self, path: Path, manifest: dict[str, Any] | None) -> None:
        self.prompt_builder.set_tests_manifest_path(path)
        self.tests_manifest = manifest

    async def run(
        self,
        task: dict[str, Any],
        phase: Phase,
        sem: asyncio.Semaphore | None,
        workspace_dir: Path | None = None,
        tests_dir: Path | None = None,
        docs_dir: Path | None = None,
        opencode_directory: Path | None = None,
        model_provider: str | None = None,
        model_id: str | None = None,
    ) -> None:
        task_id = task["id"]
        task_title = task.get("title", task_id)
        logger.info(f"Task {task_id}: Starting phase {phase.value} (title: {task_title})")

        if sem is None:
            await self._run_body(
                task,
                phase,
                workspace_dir=workspace_dir,
                tests_dir=tests_dir,
                docs_dir=docs_dir,
                opencode_directory=opencode_directory,
                model_provider=model_provider,
                model_id=model_id,
            )
            return
        async with sem:
            await self._run_body(
                task,
                phase,
                workspace_dir=workspace_dir,
                tests_dir=tests_dir,
                docs_dir=docs_dir,
                opencode_directory=opencode_directory,
                model_provider=model_provider,
                model_id=model_id,
            )

    async def _run_body(
        self,
        task: dict[str, Any],
        phase: Phase,
        workspace_dir: Path | None = None,
        tests_dir: Path | None = None,
        docs_dir: Path | None = None,
        opencode_directory: Path | None = None,
        model_provider: str | None = None,
        model_id: str | None = None,
    ) -> None:
        task_id = task["id"]
        attempt = self._next_attempt(task_id, phase.value)
        if attempt > self.max_phase_attempts:
            reason = f"{phase.value} exceeded max attempts"
            self.store.update_status(task_id, "blocked", blocked_reason=reason, retry_at=None)
            self.store.add_log("error", reason, task_id)
            self.store.add_log_event(
                "error",
                "phase.max_attempts_exceeded",
                task_id,
                step=phase.value,
                phase=phase.value,
                max_attempts=self.max_phase_attempts,
            )
            return

        artifact_dir = self.state_machine.artifacts_dir / task_id
        artifact_dir.mkdir(parents=True, exist_ok=True)
        artifact_path_str = str(
            artifact_path(
                self.state_machine.artifacts_dir,
                task_id,
                self.state_machine.specs[phase].filename,
            )
        )
        run_id = self.store.create_task_run(
            task_id,
            phase.value,
            attempt,
            "in_progress",
            artifact_path_str,
        )
        self.store.update_status(task_id, "in_progress", blocked_reason=None, retry_at=None)
        payload = task.get("payload", task)
        self.store.add_log_event(
            "info",
            "phase.started",
            task_id,
            step=phase.value,
            phase=phase.value,
            attempt=attempt,
            task_title=payload.get("title") if isinstance(payload, dict) else None,
            model_provider=model_provider,
            model_id=model_id,
        )

        try:
            prompt = self.prompt_builder.build(
                phase,
                payload,
                tests_manifest=self.tests_manifest,
                workspace_dir=workspace_dir,
                tests_dir=tests_dir,
                docs_dir=docs_dir,
            )
            result = await asyncio.to_thread(
                self.opencode.run_agent,
                phase_agent_name(phase),
                payload,
                prompt,
                str(opencode_directory) if opencode_directory else None,
                model_provider,
                model_id,
            )

            if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                return

            if not result.ok:
                message = result.error or "opencode error"
                if result.body:
                    message = f"{message}\n{result.body}"
                if _is_transient_error(message):
                    if self._complete_if_artifact_valid(run_id, task_id, artifact_path_str, phase):
                        return
                    self.store.add_agent_log("opencode_warn", message, task_id)
                    self._schedule_retry(run_id, task_id, artifact_path_str, message, attempt, phase)
                    return
                if self._complete_if_artifact_valid(run_id, task_id, artifact_path_str, phase):
                    return
                self.store.add_agent_log("opencode_error", message, task_id)
                if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                    return
                self.store.update_task_run_status(run_id, "blocked", artifact_path_str, message)
                self.store.update_status(task_id, "blocked", blocked_reason=message, retry_at=None)
                self.store.add_log_event(
                    "error",
                    "phase.failed",
                    task_id,
                    step=phase.value,
                    phase=phase.value,
                    reason=message,
                )
                return

            if self._log_opencode_response(task_id, result.text, phase):
                if self._complete_if_artifact_valid(run_id, task_id, artifact_path_str, phase):
                    return
                if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                    return
                self._schedule_retry(
                    run_id,
                    task_id,
                    artifact_path_str,
                    "agent response timed out",
                    attempt,
                    phase,
                )
                return

            artifact = self.state_machine.load_artifacts(task_id)
            phase_artifact = _phase_artifact(artifact, phase)
            if not phase_artifact or not phase_artifact.valid:
                reason = f"{phase.value} artifact missing or invalid"
                if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                    return
                self.store.update_task_run_status(
                    run_id,
                    "blocked",
                    artifact_path_str,
                    "artifact missing or invalid",
                )
                self.store.update_status(task_id, "blocked", blocked_reason=reason, retry_at=None)
                self.store.add_log_event(
                    "error",
                    "phase.artifact.invalid",
                    task_id,
                    step=phase.value,
                    phase=phase.value,
                    reason=reason,
                )
                return

            if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                return
            self._mark_phase_complete(run_id, task_id, artifact_path_str, phase, phase_artifact)
        except Exception as exc:
            if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                return
            self.store.add_agent_log("opencode_error", f"Unhandled error: {exc}", task_id)
            self.store.update_task_run_status(run_id, "blocked", artifact_path_str, str(exc))
            reason = f"{phase.value} failed"
            self.store.update_status(task_id, "blocked", blocked_reason=str(exc), retry_at=None)
            self.store.add_log("error", reason, task_id)

    def _next_attempt(self, task_id: str, phase: str) -> int:
        latest = self.store.get_latest_run(task_id, phase)
        if not latest:
            return 1
        return int(latest["attempt"]) + 1

    def _log_opencode_response(self, task_id: str, text: str | None, phase: Phase) -> bool:
        if not text:
            return False
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict) and parsed.get("timed_out"):
                self.store.add_agent_log(
                    "opencode_warn",
                    "agent response timed out; agent may still be running",
                    task_id,
                )
                self.store.add_log_event(
                    "warn",
                    "phase.response.timed_out",
                    task_id,
                    step=phase.value,
                    phase=phase.value,
                )
                return True
            pretty = json.dumps(parsed, indent=2, ensure_ascii=True, sort_keys=True)
            self.store.add_agent_log("opencode", pretty, task_id)
        except json.JSONDecodeError:
            self.store.add_agent_log("opencode", text, task_id)
        return False

    def _schedule_retry(
        self,
        run_id: int,
        task_id: str,
        artifact_path_str: str,
        reason: str,
        attempt: int,
        phase: Phase,
    ) -> None:
        delay = _retry_delay_seconds(attempt)
        retry_at = (datetime.now(timezone.utc) + timedelta(seconds=delay)).isoformat(timespec="seconds")
        self.store.update_task_run_status(run_id, "retry_scheduled", artifact_path_str, reason)
        self.store.schedule_retry(task_id, retry_at, reason)
        self.store.add_log_event(
            "warn",
            "phase.retry_scheduled",
            task_id,
            step=phase.value,
            phase=phase.value,
            delay_seconds=delay,
            reason=reason,
        )

    def _abort_if_stopped(self, task_id: str, run_id: int, artifact_path_str: str) -> bool:
        task = self.store.get_task(task_id)
        if task and task.get("status") == "stopped":
            self.store.update_task_run_status(run_id, "stopped", artifact_path_str, "stopped by user")
            self.store.add_log_event(
                "info",
                "task.stopped",
                task_id,
                reason="stopped by user",
            )
            return True
        return False

    def _complete_if_artifact_valid(
        self,
        run_id: int,
        task_id: str,
        artifact_path_str: str,
        phase: Phase,
    ) -> bool:
        artifact = self.state_machine.load_artifacts(task_id)
        phase_artifact = _phase_artifact(artifact, phase)
        if not phase_artifact or not phase_artifact.valid:
            return False
        self._mark_phase_complete(run_id, task_id, artifact_path_str, phase, phase_artifact)
        return True

    def _mark_phase_complete(
        self,
        run_id: int,
        task_id: str,
        artifact_path_str: str,
        phase: Phase,
        phase_artifact: Any,
    ) -> None:
        status = getattr(phase_artifact, "status", None)
        status_label = f" ({status})" if status else ""
        self.store.update_task_run_status(run_id, "done", artifact_path_str)
        self.store.update_status(task_id, "pending", blocked_reason=None, retry_at=None)
        self.store.add_log_event(
            "info",
            "phase.completed",
            task_id,
            step=phase.value,
            phase=phase.value,
            status=status,
        )


def phase_agent_name(phase: Phase) -> str:
    return {
        Phase.IMPLEMENT: "artisan",
        Phase.REVIEW: "inquisitor",
        Phase.PATCH: "surgeon",
        Phase.QA: "sabateur",
        Phase.DOCS: "scribe",
    }[phase]


def _phase_artifact(artifacts: Any, phase: Phase):
    return {
        Phase.IMPLEMENT: artifacts.implement,
        Phase.REVIEW: artifacts.review,
        Phase.PATCH: artifacts.patch,
        Phase.QA: artifacts.qa,
        Phase.DOCS: artifacts.docs,
    }[phase]


def _is_transient_error(message: str) -> bool:
    lowered = message.lower()
    tokens = (
        "timeout",
        "timed out",
        "temporarily",
        "connection",
        "unavailable",
        "rate limit",
        "rate-limit",
    )
    return any(token in lowered for token in tokens)


def _retry_delay_seconds(attempt: int) -> int:
    base = 10
    max_delay = 300
    delay = base * (2 ** max(attempt - 1, 0))
    return min(int(delay), max_delay)
