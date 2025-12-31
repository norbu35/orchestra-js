"""Task scheduler with bounded concurrency and phase-based orchestration."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import yaml

from artifacts import artifact_path
from context_builders import review_context, tests_context
from opencode_client import OpencodeClient
from plan_io import load_plan
from plan_repair import (
    build_plan_repair_prompt,
    extract_latest_message_text,
    extract_yaml_from_text,
    merge_repaired_tasks,
    parse_repaired_payload,
)
from plan_validation import PlanValidationError, format_plan_errors, validate_plan
from prompts import build_prompt
from state_machine import Phase, StateMachine
from store import Store
from tests_manifest import load_tests_manifest, resolve_tests_manifest_path


class Scheduler:
    def __init__(
        self,
        store: Store,
        plan_path: str,
        opencode_client: OpencodeClient,
        state_machine: StateMachine,
        max_concurrency: int,
        max_phase_attempts: int,
        artifacts_dir: Path,
        workspace_dir: Path,
        tests_manifest_path: Path,
        plan_repair_max_attempts: int,
    ) -> None:
        self.store = store
        self.plan_path = plan_path
        self.opencode = opencode_client
        self.state_machine = state_machine
        self.max_concurrency = max_concurrency
        self.max_phase_attempts = max_phase_attempts
        self.artifacts_dir = artifacts_dir
        self.workspace_dir = workspace_dir
        self.tests_manifest_path = tests_manifest_path
        self.tests_manifest: dict[str, Any] | None = None
        self.plan_repair_max_attempts = plan_repair_max_attempts
        self.running = False
        self.paused = False
        self._stop = False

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
                done = {t["id"] for t in tasks if t["status"] == "done"}
                in_flight = {r["task_id"] for r in self.store.list_active_runs()}

                ready = []
                for task in tasks:
                    if task["id"] in in_flight:
                        continue
                    if task["status"] in {"blocked", "archived"}:
                        continue
                    if not set(task.get("depends_on", [])).issubset(done):
                        continue
                    decision = self.state_machine.decide_next(task["id"])
                    if decision.blocked:
                        self.store.update_status(task["id"], "blocked")
                        if decision.reason:
                            self.store.add_log("warn", decision.reason, task["id"])
                        continue
                    if decision.phase is None:
                        if task["status"] != "done":
                            self.store.update_status(task["id"], "done")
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
                    asyncio.create_task(self._run_phase(task, phase, sem))

                await asyncio.sleep(0.2)
        finally:
            self.running = False
            self._stop = False

    async def _run_phase(self, task: dict[str, Any], phase: Phase, sem: asyncio.Semaphore) -> None:
        async with sem:
            task_id = task["id"]
            attempt = self._next_attempt(task_id, phase.value)
            if attempt > self.max_phase_attempts:
                self.store.update_status(task_id, "blocked")
                self.store.add_log("error", f"{phase.value} exceeded max attempts", task_id)
                return

            artifact_dir = self.state_machine.artifacts_dir / task_id
            artifact_dir.mkdir(parents=True, exist_ok=True)
            artifact_path_str = str(artifact_path(self.state_machine.artifacts_dir, task_id, self.state_machine.specs[phase].filename))
            run_id = self.store.create_task_run(task_id, phase.value, attempt, "in_progress", artifact_path_str)
            self.store.update_status(task_id, "in_progress")
            self.store.add_log("info", f"{phase.value} started", task_id)

            try:
                payload = task.get("payload", task)
                extra_parts: list[str] = []
                tests_context_text = tests_context(
                    phase,
                    payload,
                    self.tests_manifest_path,
                    self.tests_manifest,
                )
                if tests_context_text:
                    extra_parts.append(tests_context_text)
                if phase == Phase.REVIEW:
                    extra_parts.append(review_context(self.workspace_dir))
                extra_context = "\n\n".join(extra_parts) if extra_parts else None
                prompt = build_prompt(
                    phase,
                    payload,
                    self.state_machine.artifacts_dir,
                    self.workspace_dir,
                    extra_context=extra_context,
                )
                result = await asyncio.to_thread(self.opencode.run_agent, phase_agent_name(phase), payload, prompt)

                if not result.ok:
                    message = result.error or "opencode error"
                    if result.body:
                        message = f"{message}\n{result.body}"
                    if "timeout" in message.lower():
                        self.store.add_agent_log("opencode_warn", message, task_id)
                        self.store.update_task_run_status(run_id, "blocked", artifact_path_str, message)
                        self.store.update_status(task_id, "blocked")
                        self.store.add_log("warn", "opencode timeout; agent may still be running", task_id)
                        return
                    self.store.add_agent_log("opencode_error", message, task_id)
                    self.store.update_task_run_status(run_id, "blocked", artifact_path_str, message)
                    self.store.update_status(task_id, "blocked")
                    self.store.add_log("error", f"{phase.value} failed", task_id)
                    return

                if self._log_opencode_response(task_id, result.text):
                    self.store.update_task_run_status(run_id, "blocked", artifact_path_str, "agent response timed out")
                    self.store.update_status(task_id, "blocked")
                    self.store.add_log("warn", "agent response timed out", task_id)
                    return

                artifact = self.state_machine.load_artifacts(task_id)
                phase_artifact = _phase_artifact(artifact, phase)
                if not phase_artifact or not phase_artifact.is_ok():
                    self.store.update_task_run_status(run_id, "blocked", artifact_path_str, "artifact missing or invalid")
                    self.store.update_status(task_id, "blocked")
                    self.store.add_log("error", f"{phase.value} artifact missing or invalid", task_id)
                    return

                self.store.update_task_run_status(run_id, "done", artifact_path_str)
                self.store.update_status(task_id, "pending")
                self.store.add_log("info", f"{phase.value} completed", task_id)
            except Exception as exc:
                self.store.add_agent_log("opencode_error", f"Unhandled error: {exc}", task_id)
                self.store.update_task_run_status(run_id, "blocked", artifact_path_str, str(exc))
                self.store.update_status(task_id, "blocked")
                self.store.add_log("error", f"{phase.value} failed", task_id)

    def _next_attempt(self, task_id: str, phase: str) -> int:
        latest = self.store.get_latest_run(task_id, phase)
        if not latest:
            return 1
        return int(latest["attempt"]) + 1

    def _log_opencode_response(self, task_id: str, text: str | None) -> bool:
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
                self.store.add_log("warn", "agent response timed out", task_id)
                return True
            pretty = json.dumps(parsed, indent=2, ensure_ascii=True, sort_keys=True)
            self.store.add_agent_log("opencode", pretty, task_id)
        except json.JSONDecodeError:
            self.store.add_agent_log("opencode", text, task_id)
        return False


def phase_agent_name(phase: Phase) -> str:
    return {
        Phase.IMPLEMENT: "artisan",
        Phase.REVIEW: "inquisitor",
        Phase.PATCH: "surgeon",
        Phase.QA: "sabateur",
    }[phase]


def _phase_artifact(artifacts: Any, phase: Phase):
    return {
        Phase.IMPLEMENT: artifacts.implement,
        Phase.REVIEW: artifacts.review,
        Phase.PATCH: artifacts.patch,
        Phase.QA: artifacts.qa,
    }[phase]
