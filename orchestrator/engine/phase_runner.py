"""Phase runner for executing individual task phases with enhanced logging."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from engine.artifacts import artifact_path
from infra.llm_client import LLMClient
from engine.prompt_builder import PromptBuilder
from engine.state_machine import Phase, StateMachine
from infra.store import Store, generate_correlation_id
from infra.token_helper import extract_token_info
from infra.error_classification import classify_error, ErrorType, ErrorCategory, get_error_type_name, get_error_category_name
from planning.tests_manifest import load_tests_manifest, resolve_tests_manifest_path

logger = logging.getLogger("orchestrator.phase")


class PhaseRunner:
    def __init__(
        self,
        store: Store,
        opencode_client: LLMClient,
        state_machine: StateMachine,
        prompt_builder: PromptBuilder,
        max_phase_attempts: int,
        artifact_wait_seconds: int = 0,
    ) -> None:
        self.store = store
        self.opencode = opencode_client
        self.state_machine = state_machine
        self.prompt_builder = prompt_builder
        self.max_phase_attempts = max_phase_attempts
        self.artifact_wait_seconds = max(0, int(artifact_wait_seconds))
        self.tests_manifest: dict[str, Any] | None = None

    def update_tests_manifest(self, path: Path, manifest: dict[str, Any] | None) -> None:
        self.prompt_builder.set_tests_manifest_path(path)
        self.tests_manifest = manifest

    async def run(
        self,
        task: dict[str, Any],
        phase: Phase,
        sem: asyncio.Semaphore | None = None,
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
            self.store.update_status(task_id, "blocked", blocked_reason=reason, blocked_phase=phase.value, retry_at=None)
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
        correlation_id = generate_correlation_id(task_id, phase.value, attempt)
        self.store.update_status(task_id, "in_progress", blocked_reason=None, blocked_phase=None, retry_at=None)
        payload = task.get("payload", task)
        self.store.add_log_event(
            "info",
            "phase.started",
            task_id,
            step=phase.value,
            phase=phase.value,
            attempt=attempt,
            correlation_id=correlation_id,
            task_title=payload.get("title") if isinstance(payload, dict) else None,
            model_provider=model_provider,
            model_id=model_id,
        )

        opencode_start = time.time()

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
                error_type, error_category, retryable = classify_error(message)
                if error_category in [ErrorCategory.TRANSIENT, ErrorCategory.TIMEOUT]:
                    if await self._complete_if_artifact_valid(run_id, task_id, artifact_path_str, phase):
                        return
                    self.store.add_agent_log(
                        "opencode_warn",
                        message,
                        task_id,
                        phase=phase.value,
                        agent_name=phase_agent_name(phase),
                        model_provider=model_provider,
                        model_id=model_id,
                        correlation_id=correlation_id,
                        duration_ms=int((time.time() - opencode_start) * 1000),
                        attempt=attempt,
                        error_type=get_error_type_name(error_type),
                        error_category=get_error_category_name(error_category),
                        retryable=retryable,
                    )
                    self._schedule_retry(run_id, task_id, artifact_path_str, message, attempt, phase)
                    return
                if await self._complete_if_artifact_valid(run_id, task_id, artifact_path_str, phase):
                    return
                self.store.add_agent_log(
                    "opencode_error",
                    message,
                    task_id,
                    phase=phase.value,
                    agent_name=phase_agent_name(phase),
                    model_provider=model_provider,
                    model_id=model_id,
                    correlation_id=correlation_id,
                    duration_ms=int((time.time() - opencode_start) * 1000),
                    attempt=attempt,
                    error_type=get_error_type_name(error_type),
                    error_category=get_error_category_name(error_category),
                    retryable=retryable,
                )
                if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                    return
                self.store.update_task_run_status(run_id, "blocked", artifact_path_str, message)
                self.store.update_status(task_id, "blocked", blocked_reason=message, blocked_phase=phase.value, retry_at=None)
                self.store.add_log_event(
                    "error",
                    "phase.failed",
                    task_id,
                    step=phase.value,
                    phase=phase.value,
                    reason=message,
                )
                return

            parsed: dict[str, Any] | None = None
            if result.text:
                try:
                    parsed = json.loads(result.text)
                except json.JSONDecodeError:
                    parsed = None
            is_timeout = isinstance(parsed, dict) and bool(parsed.get("timed_out"))
            if is_timeout:
                if await self._complete_if_artifact_valid(run_id, task_id, artifact_path_str, phase):
                    return
                if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                    return
                self.store.add_agent_log(
                    "opencode_warn",
                    "agent response timed out; agent may still be running",
                    task_id,
                    phase=phase.value,
                    agent_name=phase_agent_name(phase),
                    model_provider=model_provider,
                    model_id=model_id,
                    correlation_id=correlation_id,
                    duration_ms=int((time.time() - opencode_start) * 1000),
                    attempt=attempt,
                    is_timeout=True,
                )
                self.store.add_log_event(
                    "warn",
                    "phase.response.timed_out",
                    task_id,
                    step=phase.value,
                    phase=phase.value,
                    attempt=attempt,
                    correlation_id=correlation_id,
                )
                self._schedule_retry(
                    run_id,
                    task_id,
                    artifact_path_str,
                    "agent response timed out",
                    attempt,
                    phase,
                )
                return

            try:
                token_info = extract_token_info(result.text)
            except Exception:
                token_info = {}
            tokens_in = token_info.get("tokens_in", 0)
            tokens_out = token_info.get("tokens_out", 0)
            self.store.add_agent_log(
                "opencode",
                message=result.text or "",
                task_id=task_id,
                phase=phase.value,
                agent_name=phase_agent_name(phase),
                model_provider=model_provider,
                model_id=model_id,
                correlation_id=correlation_id,
                tokens_in=tokens_in if tokens_in else None,
                tokens_out=tokens_out if tokens_out else None,
                duration_ms=int((time.time() - opencode_start) * 1000),
                attempt=attempt,
            )

            artifact = self.state_machine.load_artifacts(task_id)
            phase_artifact = _phase_artifact(artifact, phase)
            if not phase_artifact or not phase_artifact.valid:
                waited = await self._wait_for_phase_artifact(task_id, phase, run_id, artifact_path_str)
                if waited is not None:
                    if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                        return
                    self._mark_phase_complete(run_id, task_id, artifact_path_str, phase, waited)
                    return

                if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                    return
                reason = f"{phase.value} artifact missing or invalid"
                self.store.add_log_event(
                    "warn",
                    "phase.artifact.missing_or_invalid",
                    task_id,
                    step=phase.value,
                    phase=phase.value,
                    reason=reason,
                    waited_seconds=self.artifact_wait_seconds or None,
                )
                self._schedule_retry(
                    run_id,
                    task_id,
                    artifact_path_str,
                    "artifact missing or invalid",
                    attempt,
                    phase,
                )
                return

            if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                return
            self._mark_phase_complete(run_id, task_id, artifact_path_str, phase, phase_artifact)
        except Exception as exc:
            if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                return
            error_type, error_category, retryable = classify_error(str(exc))
            self.store.add_agent_log(
                "opencode_error",
                f"Unhandled error: {exc}",
                task_id,
                phase=phase.value,
                agent_name=phase_agent_name(phase),
                model_provider=model_provider,
                model_id=model_id,
                correlation_id=correlation_id,
                duration_ms=int((time.time() - opencode_start) * 1000),
                attempt=attempt,
                error_type=get_error_type_name(error_type),
                error_category=get_error_category_name(error_category),
                retryable=retryable,
            )
            self.store.update_task_run_status(run_id, "blocked", artifact_path_str, str(exc))
            reason = f"{phase.value} failed"
            self.store.update_status(task_id, "blocked", blocked_reason=str(exc), blocked_phase=phase.value, retry_at=None)
            self.store.add_log("error", reason, task_id)

    def _next_attempt(self, task_id: str, phase: str) -> int:
        latest = self.store.get_latest_run(task_id, phase)
        if not latest:
            return 1
        return int(latest["attempt"]) + 1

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

    async def _wait_for_phase_artifact(
        self,
        task_id: str,
        phase: Phase,
        run_id: int,
        artifact_path_str: str,
    ) -> Any | None:
        if self.artifact_wait_seconds <= 0:
            return None

        deadline = time.monotonic() + self.artifact_wait_seconds
        while time.monotonic() < deadline:
            if self._abort_if_stopped(task_id, run_id, artifact_path_str):
                return None
            artifacts = self.state_machine.load_artifacts(task_id)
            phase_artifact = _phase_artifact(artifacts, phase)
            if phase_artifact and getattr(phase_artifact, "valid", False):
                return phase_artifact
            await asyncio.sleep(0.5)
        return None

    async def _complete_if_artifact_valid(
        self,
        run_id: int,
        task_id: str,
        artifact_path_str: str,
        phase: Phase,
    ) -> bool:
        artifact = self.state_machine.load_artifacts(task_id)
        phase_artifact = _phase_artifact(artifact, phase)
        if not phase_artifact or not phase_artifact.valid:
            phase_artifact = await self._wait_for_phase_artifact(task_id, phase, run_id, artifact_path_str)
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
        self.store.update_status(task_id, "pending", blocked_reason=None, blocked_phase=None, retry_at=None)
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
        Phase.INTEGRATE: "mediator",
    }[phase]


def _phase_artifact(artifacts: Any, phase: Phase):
    return {
        Phase.IMPLEMENT: artifacts.implement,
        Phase.REVIEW: artifacts.review,
        Phase.PATCH: artifacts.patch,
        Phase.QA: artifacts.qa,
        Phase.DOCS: artifacts.docs,
        Phase.INTEGRATE: artifacts.integrate,
    }[phase]


def _retry_delay_seconds(attempt: int) -> int:
    base = 10
    max_delay = 300
    delay = base * (2 ** max(attempt - 1, 0))
    return min(int(delay), max_delay)
