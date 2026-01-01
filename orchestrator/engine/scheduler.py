"""Task scheduler with bounded concurrency and phase-based orchestration."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

import yaml

from infra.llm_client import LLMClient
from planning.plan_io import load_plan
from planning.plan_repair import (
    build_plan_repair_prompt,
    extract_latest_message_text,
    extract_yaml_from_text,
    merge_repaired_tasks,
    parse_repaired_payload,
)
from planning.plan_validation import PlanValidationError, format_plan_errors, validate_plan
from engine.prompt_builder import PromptBuilder
from engine.phase_runner import PhaseRunner
from engine.state_machine import Phase, StateMachine
from engine.worktrees import WorktreeManager, TaskWorktree
from infra.store import Store
from infra.config import ModelSpec
from planning.tests_manifest import load_tests_manifest, resolve_tests_manifest_path

logger = logging.getLogger("orchestrator.scheduler")


@dataclass
class ModelGate:
    spec: ModelSpec | None
    capacity: int
    in_flight: int = 0

    def available(self) -> bool:
        return self.in_flight < self.capacity

    def acquire(self) -> bool:
        if self.in_flight >= self.capacity:
            return False
        self.in_flight += 1
        return True

    def release(self) -> None:
        if self.in_flight > 0:
            self.in_flight -= 1


class Scheduler:
    def __init__(
        self,
        store: Store,
        plan_path: str,
        opencode_client: LLMClient,
        state_machine: StateMachine,
        max_concurrency: int,
        max_phase_attempts: int,
        artifacts_dir: Path,
        project_root: Path,
        workspace_dir: Path,
        tests_dir: Path,
        docs_dir: Path,
        tests_manifest_path: Path,
        docs_policy_path: Path,
        plan_repair_max_attempts: int,
        worktree_manager: WorktreeManager | None = None,
        model_pool: list[ModelSpec] | None = None,
    ) -> None:
        self.store = store
        self.plan_path = plan_path
        self.opencode = opencode_client
        self.state_machine = state_machine
        self.max_concurrency = max_concurrency
        self.max_phase_attempts = max_phase_attempts
        self.artifacts_dir = artifacts_dir
        self.project_root = project_root
        self.workspace_dir = workspace_dir
        self.tests_dir = tests_dir
        self.docs_dir = docs_dir
        self.tests_manifest_path = tests_manifest_path
        self.docs_policy_path = docs_policy_path
        self.worktree_manager = worktree_manager
        self.tests_manifest: dict[str, Any] | None = None
        self.plan_repair_max_attempts = plan_repair_max_attempts
        self.running = False
        self.paused = False
        self._stop = False
        self.model_pool = model_pool or []
        self._model_rr_index = 0
        logger.info(
            f"Scheduler initialized: concurrency={max_concurrency}, "
            f"max_attempts={max_phase_attempts}, worktree={worktree_manager is not None}"
        )
        self.prompt_builder = PromptBuilder(
            artifacts_dir,
            project_root,
            workspace_dir,
            tests_dir,
            docs_dir,
            tests_manifest_path,
            docs_policy_path,
        )
        self.phase_runner = PhaseRunner(
            store,
            opencode_client,
            state_machine,
            self.prompt_builder,
            max_phase_attempts,
        )

    def load_plan_into_store(self) -> None:
        plan_path = Path(self.plan_path)
        logger.info(f"Loading plan from: {plan_path}")
        self.store.add_log_event(
            "info",
            "plan.load.started",
            None,
            step="plan",
            plan_path=str(plan_path),
        )
        plan = load_plan(plan_path)
        manifest_path = resolve_tests_manifest_path(plan_path, self.tests_manifest_path)
        self.tests_manifest_path = manifest_path
        if not manifest_path.exists():
            logger.error(f"Tests manifest not found: {manifest_path}")
            self.store.add_log_event(
                "error",
                "tests.manifest.missing",
                None,
                step="plan",
                manifest_path=str(manifest_path),
            )
            raise ValueError(f"tests manifest missing at {manifest_path}")
        manifest = load_tests_manifest(manifest_path)
        if manifest is None:
            self.store.add_log_event(
                "error",
                "tests.manifest.invalid",
                None,
                step="plan",
                manifest_path=str(manifest_path),
            )
            raise ValueError(f"tests manifest invalid at {manifest_path}")
        self.store.add_log_event(
            "info",
            "tests.manifest.loaded",
            None,
            step="plan",
            manifest_path=str(manifest_path),
        )
        self.tests_manifest = manifest
        self.phase_runner.update_tests_manifest(manifest_path, manifest)
        errors = validate_plan(plan, manifest)
        if errors:
            self.store.add_log_event(
                "warn",
                "plan.validation.failed",
                None,
                step="plan",
                error_count=len(errors),
            )
            plan = self._repair_plan(plan_path, plan, errors, manifest)
        else:
            self.store.add_log_event(
                "info",
                "plan.validated",
                None,
                step="plan",
                task_count=len(plan.get("tasks", [])),
            )
        plan_task_ids = cast(list[str], [task.get("id") for task in plan.get("tasks", []) if isinstance(task, dict) and task.get("id")])
        self.store.archive_tasks_not_in(plan_task_ids)
        for task in plan.get("tasks", []):
            task_id = task["id"]
            depends_on = task.get("depends_on", [])
            self.store.upsert_task(task_id, "pending", task, depends_on)
        self.store.add_log_event(
            "info",
            "plan.loaded",
            None,
            step="plan",
            task_count=len(plan_task_ids),
        )

    def _repair_plan(
        self,
        plan_path: Path,
        plan: dict[str, Any],
        errors: list[PlanValidationError],
        manifest: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if not _errors_repairable(errors):
            message = format_plan_errors(errors)
            self.store.add_log_event(
                "error",
                "plan.validation.unrepairable",
                None,
                step="plan",
                error_count=len(errors),
            )
            raise ValueError(message)
        self.store.add_log_event(
            "warn",
            "plan.repair.started",
            None,
            step="plan",
            error_count=len(errors),
        )
        current_plan = plan
        last_errors = errors
        for attempt in range(1, self.plan_repair_max_attempts + 1):
            invalid_ids = sorted({err.task_id for err in last_errors if err.task_id})
            if invalid_ids:
                self.store.add_log_event(
                    "warn",
                    "plan.repair.targeting",
                    None,
                    step="plan",
                    task_ids=invalid_ids,
                    attempt=attempt,
                )
            prompt = build_plan_repair_prompt(
                current_plan,
                invalid_ids,
                last_errors,
                manifest,
                plan_path,
                attempt,
                self.plan_repair_max_attempts,
            )
            result = self.opencode.run_agent(
                "strategist",
                {"id": "PLAN_REPAIR", "title": "Plan repair"},
                prompt,
            )
            if not result.ok:
                self.store.add_log_event(
                    "error",
                    "plan.repair.failed",
                    None,
                    step="plan",
                    attempt=attempt,
                    reason=result.error or "opencode error",
                )
                continue

            response_text = extract_latest_message_text(result.text)
            if not response_text:
                self.store.add_log_event(
                    "error",
                    "plan.repair.no_text",
                    None,
                    step="plan",
                    attempt=attempt,
                )
                continue

            yaml_text = extract_yaml_from_text(response_text)
            if not yaml_text:
                self.store.add_log_event(
                    "error",
                    "plan.repair.no_yaml",
                    None,
                    step="plan",
                    attempt=attempt,
                )
                continue

            repaired_payload = parse_repaired_payload(yaml_text)
            if not repaired_payload:
                self.store.add_log_event(
                    "error",
                    "plan.repair.invalid_yaml",
                    None,
                    step="plan",
                    attempt=attempt,
                )
                continue

            updated_plan = merge_repaired_tasks(current_plan, repaired_payload, invalid_ids)
            last_errors = validate_plan(updated_plan, manifest)
            if not last_errors:
                plan_path.write_text(yaml.safe_dump(updated_plan, sort_keys=False).rstrip() + "\n", encoding="utf-8")
                self.store.add_log_event(
                    "info",
                    "plan.repair.succeeded",
                    None,
                    step="plan",
                    attempt=attempt,
                )
                return updated_plan
            else:
                self.store.add_log_event(
                    "warn",
                    "plan.repair.validation_failed",
                    None,
                    step="plan",
                    attempt=attempt,
                )
            current_plan = updated_plan

        raise ValueError(format_plan_errors(last_errors))

    def stop(self) -> None:
        self._stop = True
        self.paused = False
        self.store.add_log_event(
            "info",
            "scheduler.stop.requested",
            None,
            step="scheduler",
        )

    def pause(self) -> None:
        self.paused = True
        self.store.add_log_event(
            "info",
            "scheduler.paused",
            None,
            step="scheduler",
        )

    def resume(self) -> None:
        self.paused = False
        self.store.add_log_event(
            "info",
            "scheduler.resumed",
            None,
            step="scheduler",
        )

    def _resolve_task_worktree(self, task_id: str) -> TaskWorktree:
        if not self.worktree_manager:
            return TaskWorktree(
                root=None,
                workspace_dir=self.workspace_dir,
                tests_dir=self.tests_dir,
                docs_dir=self.docs_dir,
                opencode_directory=self.workspace_dir,
            )
        return self.worktree_manager.prepare_task(task_id, self.workspace_dir, self.tests_dir, self.docs_dir)

    async def run_loop(self) -> None:
        self._stop = False
        self.running = True
        model_gates = self._build_model_gates()
        self._model_rr_index = 0
        pool_summary = [
            {"provider": gate.spec.provider_id, "model": gate.spec.model_id}
            for gate in model_gates
            if gate.spec
        ]
        total_capacity = self.max_concurrency * max(len(model_gates), 1)
        logger.info(f"Scheduler loop started: concurrency={self.max_concurrency}, gates={len(model_gates)}, total_capacity={total_capacity}")
        logger.debug(f"Model pool: {pool_summary}")

        self.store.add_log_event(
            "info",
            "scheduler.loop.started",
            None,
            step="scheduler",
            per_model_capacity=self.max_concurrency,
            total_capacity=total_capacity,
            model_pool=pool_summary,
        )
        exit_reason: str | None = None
        loop_iteration = 0
        try:
            while not self._stop:
                loop_iteration += 1
                tasks = self.store.list_tasks()
                if self._stop:
                    exit_reason = "stop_requested"
                    break
                done = {t["id"] for t in tasks if t["status"] == "done"}
                in_flight = {r["task_id"] for r in self.store.list_active_runs()}
                progressed = False

                ready = []
                for task in tasks:
                    task_id = task["id"]
                    if task_id in in_flight:
                        continue
                    if task["status"] in {"blocked", "archived"}:
                        continue
                    if task["status"] == "retry_scheduled":
                        retry_at = _parse_iso(task.get("retry_at"))
                        if retry_at is None or retry_at <= datetime.now(timezone.utc):
                            self.store.update_status(task_id, "pending", blocked_reason=None, retry_at=None)
                            progressed = True
                        else:
                            continue
                    if not set(task.get("depends_on", [])).issubset(done):
                        continue
                    decision = self.state_machine.decide_next(task_id)
                    if decision.blocked:
                        self.store.update_status(
                            task_id,
                            "blocked",
                            blocked_reason=decision.reason or "blocked by state machine",
                            retry_at=None,
                        )
                        progressed = True
                        if decision.reason:
                            logger.debug(f"Task {task_id}: blocked - {decision.reason}")
                            self.store.add_log_event(
                                "warn",
                                "task.blocked",
                                task_id,
                                step="scheduler",
                                reason=decision.reason,
                            )
                        continue
                    if decision.phase is None:
                        if task["status"] != "done":
                            if self.worktree_manager:
                                merged = await asyncio.to_thread(
                                    self.worktree_manager.finalize_task,
                                    task["id"],
                                )
                                if not merged:
                                    self.store.update_status(
                                        task["id"],
                                        "blocked",
                                        blocked_reason="worktree merge failed",
                                        retry_at=None,
                                    )
                                    progressed = True
                                    self.store.add_log_event(
                                        "error",
                                        "task.blocked",
                                        task["id"],
                                        step="scheduler",
                                        reason="worktree merge failed",
                                    )
                                    continue
                            self.store.update_status(task["id"], "done", blocked_reason=None, retry_at=None)
                            done.add(task["id"])
                            progressed = True
                            self.store.add_log_event(
                                "info",
                                "task.completed",
                                task["id"],
                                step="scheduler",
                            )
                        continue
                    ready.append((task, decision.phase))

                if self.paused:
                    await asyncio.sleep(0.2)
                    continue

                if not ready and len(in_flight) == 0:
                    if progressed:
                        await asyncio.sleep(0.1)
                        continue
                    exit_reason = "idle"
                    break

                for task, phase in ready:
                    if self._stop:
                        exit_reason = "stop_requested"
                        break
                    gate = self._reserve_model_gate(model_gates)
                    if gate is None:
                        break
                    worktree = self._resolve_task_worktree(task["id"])
                    self.store.add_log_event(
                        "info",
                        "task.dispatched",
                        task["id"],
                        step="scheduler",
                        phase=phase.value,
                        worktree_path=str(worktree.root) if worktree.root else None,
                        model_provider=gate.spec.provider_id if gate.spec else None,
                        model_id=gate.spec.model_id if gate.spec else None,
                    )
                    asyncio.create_task(
                        self._run_with_gate(
                            task,
                            phase,
                            gate,
                            worktree,
                        )
                    )
                await asyncio.sleep(0.2)
        finally:
            if not exit_reason and self._stop:
                exit_reason = "stop_requested"
            self.store.add_log_event(
                "info",
                "scheduler.loop.stopped",
                None,
                step="scheduler",
                reason=exit_reason or "unknown",
            )
            self.running = False
            self._stop = False

    def _build_model_gates(self) -> list[ModelGate]:
        if self.model_pool:
            return [ModelGate(spec, self.max_concurrency) for spec in self.model_pool]
        return [ModelGate(None, self.max_concurrency)]

    def _reserve_model_gate(self, gates: list[ModelGate]) -> ModelGate | None:
        if not gates:
            return None
        total = len(gates)
        for offset in range(total):
            idx = (self._model_rr_index + offset) % total
            gate = gates[idx]
            if gate.acquire():
                self._model_rr_index = (idx + 1) % total
                return gate
        return None

    async def _run_with_gate(
        self,
        task: dict[str, Any],
        phase: Phase,
        gate: ModelGate,
        worktree: TaskWorktree,
    ) -> None:
        try:
            await self.phase_runner.run(
                task,
                phase,
                None,
                workspace_dir=worktree.workspace_dir,
                tests_dir=worktree.tests_dir,
                docs_dir=worktree.docs_dir,
                opencode_directory=worktree.opencode_directory,
                model_provider=gate.spec.provider_id if gate.spec else None,
                model_id=gate.spec.model_id if gate.spec else None,
            )
        finally:
            gate.release()


def _parse_iso(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _errors_repairable(errors: list[PlanValidationError]) -> bool:
    repairable_prefixes = (
        "acceptance_criteria",
        "tests_required",
        "test_names",
        "test_notes",
        "requirement_refs",
        "design_refs",
        "estimate_days",
        "on_critical_path",
        "critical_path",
        "requirement_coverage",
    )
    for err in errors:
        if not err.field:
            return False
        if not err.field.startswith(repairable_prefixes):
            return False
    return True
