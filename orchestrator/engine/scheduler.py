"""Task scheduler with bounded concurrency and phase-based orchestration."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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
from infra.store import Store
from planning.tests_manifest import load_tests_manifest, resolve_tests_manifest_path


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
        self.tests_manifest: dict[str, Any] | None = None
        self.plan_repair_max_attempts = plan_repair_max_attempts
        self.running = False
        self.paused = False
        self._stop = False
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
        plan = load_plan(plan_path)
        manifest_path = resolve_tests_manifest_path(plan_path, self.tests_manifest_path)
        self.tests_manifest_path = manifest_path
        if not manifest_path.exists():
            self.store.add_log("error", f"tests manifest not found at {manifest_path}", None)
            raise ValueError(f"tests manifest missing at {manifest_path}")
        manifest = load_tests_manifest(manifest_path)
        if manifest is None:
            self.store.add_log("error", f"tests manifest invalid at {manifest_path}", None)
            raise ValueError(f"tests manifest invalid at {manifest_path}")
        self.tests_manifest = manifest
        self.phase_runner.update_tests_manifest(manifest_path, manifest)
        errors = validate_plan(plan, manifest)
        if errors:
            plan = self._repair_plan(plan_path, plan, errors, manifest)
        plan_task_ids = [task.get("id") for task in plan.get("tasks", []) if isinstance(task, dict) and task.get("id")]
        self.store.archive_tasks_not_in(plan_task_ids)
        for task in plan.get("tasks", []):
            task_id = task["id"]
            depends_on = task.get("depends_on", [])
            self.store.upsert_task(task_id, "pending", task, depends_on)

    def _repair_plan(
        self,
        plan_path: Path,
        plan: dict[str, Any],
        errors: list[PlanValidationError],
        manifest: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if not _errors_repairable(errors):
            message = format_plan_errors(errors)
            self.store.add_log("error", "plan validation failed; errors are not auto-repairable", None)
            raise ValueError(message)
        self.store.add_log("warn", "plan validation failed; attempting repair", None)
        current_plan = plan
        last_errors = errors
        for attempt in range(1, self.plan_repair_max_attempts + 1):
            invalid_ids = sorted({err.task_id for err in last_errors if err.task_id})
            if invalid_ids:
                self.store.add_log(
                    "warn",
                    f"plan repair targeting tasks: {', '.join(invalid_ids)}",
                    None,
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
                self.store.add_log(
                    "error",
                    f"plan repair attempt {attempt} failed: {result.error or 'opencode error'}",
                    None,
                )
                continue

            response_text = extract_latest_message_text(result.text)
            if not response_text:
                self.store.add_log(
                    "error",
                    f"plan repair attempt {attempt} returned no text",
                    None,
                )
                continue

            yaml_text = extract_yaml_from_text(response_text)
            if not yaml_text:
                self.store.add_log(
                    "error",
                    f"plan repair attempt {attempt} did not return YAML",
                    None,
                )
                continue

            repaired_payload = parse_repaired_payload(yaml_text)
            if not repaired_payload:
                self.store.add_log(
                    "error",
                    f"plan repair attempt {attempt} produced invalid YAML",
                    None,
                )
                continue

            updated_plan = merge_repaired_tasks(current_plan, repaired_payload, invalid_ids)
            last_errors = validate_plan(updated_plan, manifest)
            if not last_errors:
                plan_path.write_text(yaml.safe_dump(updated_plan, sort_keys=False).rstrip() + "\n", encoding="utf-8")
                self.store.add_log(
                    "info",
                    f"plan repaired successfully on attempt {attempt}",
                    None,
                )
                return updated_plan

                self.store.add_log(
                    "warn",
                    f"plan repair attempt {attempt} failed validation",
                    None,
                )
            current_plan = updated_plan

        raise ValueError(format_plan_errors(last_errors))

    def stop(self) -> None:
        self._stop = True

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    async def run_loop(self) -> None:
        self.running = True
        sem = asyncio.Semaphore(self.max_concurrency)
        try:
            while not self._stop:
                tasks = self.store.list_tasks()
                if self._stop:
                    break
                done = {t["id"] for t in tasks if t["status"] == "done"}
                in_flight = {r["task_id"] for r in self.store.list_active_runs()}

                ready = []
                for task in tasks:
                    if task["id"] in in_flight:
                        continue
                    if task["status"] in {"blocked", "archived"}:
                        continue
                    if task["status"] == "retry_scheduled":
                        retry_at = _parse_iso(task.get("retry_at"))
                        if retry_at is None or retry_at <= datetime.now(timezone.utc):
                            self.store.update_status(task["id"], "pending", blocked_reason=None, retry_at=None)
                        else:
                            continue
                    if not set(task.get("depends_on", [])).issubset(done):
                        continue
                    decision = self.state_machine.decide_next(task["id"])
                    if decision.blocked:
                        self.store.update_status(
                            task["id"],
                            "blocked",
                            blocked_reason=decision.reason or "blocked by state machine",
                            retry_at=None,
                        )
                        if decision.reason:
                            self.store.add_log("warn", decision.reason, task["id"])
                        continue
                    if decision.phase is None:
                        if task["status"] != "done":
                            self.store.update_status(task["id"], "done", blocked_reason=None, retry_at=None)
                            self.store.add_log("info", "task completed", task["id"])
                        continue
                    ready.append((task, decision.phase))

                if self.paused:
                    await asyncio.sleep(0.2)
                    continue

                if not ready and len(in_flight) == 0:
                    break

                for task, phase in ready:
                    if sem.locked():
                        break
                    if self._stop:
                        break
                    asyncio.create_task(self.phase_runner.run(task, phase, sem))

                await asyncio.sleep(0.2)
        finally:
            self.running = False
            self._stop = False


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
    )
    for err in errors:
        if not err.field:
            return False
        if not err.field.startswith(repairable_prefixes):
            return False
    return True
