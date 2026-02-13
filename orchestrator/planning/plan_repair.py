from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

import yaml

from planning.plan_io import parse_plan_text
from planning.plan_validation import PlanValidationError
from planning.tests_manifest import manifest_commands_by_type, manifest_naming_by_type


def extract_latest_message_text(result_text: str | None) -> str | None:
    if not result_text:
        return None
    try:
        payload = json.loads(result_text)
    except Exception:
        return result_text
    latest = payload.get("latest_message")
    if isinstance(latest, dict):
        text = latest.get("text")
        if isinstance(text, str) and text.strip():
            return text
    return None


def extract_yaml_from_text(text: str) -> str | None:
    stripped = text.strip()
    if not stripped:
        return None

    fence_re = re.compile(r"```(?P<lang>[a-zA-Z0-9_-]+)?\s*\n(?P<body>.*?)```", re.DOTALL)
    candidates: list[tuple[str, str]] = []
    for match in fence_re.finditer(text):
        lang = (match.group("lang") or "").strip().lower()
        body = (match.group("body") or "").strip()
        if body:
            candidates.append((lang, body))

    # Prefer explicit YAML/YML blocks.
    for lang, body in candidates:
        if lang in {"yaml", "yml"}:
            return body

    # Otherwise, choose the first block that parses into a mapping payload.
    for _lang, body in candidates:
        parsed = parse_plan_text(body)
        if isinstance(parsed, dict) and any(key in parsed for key in ("tasks", "critical_path", "requirement_coverage")):
            return body

    # Fall back to the raw text (some models return plain YAML without fences).
    return stripped


def merge_repaired_tasks(
    plan: dict[str, Any],
    repaired_payload: dict[str, Any],
    expected_ids: list[str],
) -> dict[str, Any]:
    updated = dict(plan)
    tasks = plan.get("tasks")
    if not isinstance(tasks, list):
        return plan
    repaired_tasks = repaired_payload.get("tasks") if isinstance(repaired_payload, dict) else None
    if not isinstance(repaired_tasks, list):
        return plan
    repaired_map = {
        str(task.get("id")): task for task in repaired_tasks if isinstance(task, dict) and task.get("id")
    }
    if expected_ids:
        repaired_map = {task_id: task for task_id, task in repaired_map.items() if task_id in expected_ids}
    merged = []
    allowed_keys = {
        "id",
        "acceptance_criteria",
        "tests_required",
        "test_names",
        "test_notes",
        "requirement_refs",
        "design_refs",
        "estimate_days",
        "on_critical_path",
    }
    for task in tasks:
        if not isinstance(task, dict):
            merged.append(task)
            continue
        task_id = str(task.get("id"))
        if task_id in repaired_map:
            replacement = dict(task)
            repaired_task = repaired_map[task_id]
            for key in allowed_keys:
                if key == "id":
                    continue
                if key in repaired_task:
                    replacement[key] = repaired_task[key]
            merged.append(replacement)
        else:
            merged.append(task)
    updated["tasks"] = merged
    if "critical_path" in repaired_payload:
        updated["critical_path"] = repaired_payload["critical_path"]
    if "requirement_coverage" in repaired_payload:
        updated["requirement_coverage"] = repaired_payload["requirement_coverage"]
    return updated


def build_plan_repair_prompt(
    plan: dict[str, Any],
    invalid_ids: list[str],
    errors: Iterable[PlanValidationError],
    manifest: dict[str, Any] | None,
    plan_path: Path,
    attempt: int,
    max_attempts: int,
) -> str:
    error_lines = [
        f"- {err.task_id or '<unknown>'}: {err.field} {err.message}".strip()
        for err in errors
    ]
    manifest_summary = {
        "commands_by_type": manifest_commands_by_type(manifest),
        "naming_by_type": manifest_naming_by_type(manifest),
    }
    manifest_text = yaml.safe_dump(manifest_summary, sort_keys=False).strip() if manifest else "(missing)"
    tasks = plan.get("tasks")
    if isinstance(tasks, list) and invalid_ids:
        invalid_tasks = [
            task for task in tasks if isinstance(task, dict) and str(task.get("id")) in invalid_ids
        ]
    else:
        invalid_tasks = []
    invalid_tasks_text = yaml.safe_dump({"tasks": invalid_tasks}, sort_keys=False).strip()
    return "\n".join(
        [
            "You are STRATEGIST. Repair only the invalid tasks so the plan passes validation.",
            "Requirements:",
            "- Output YAML with top-level key: tasks (include only what you change).",
            "- Include only the tasks that need changes (by id) under tasks.",
            "- Do not change task IDs, dependencies, or scope.",
            "- You may fix: acceptance_criteria, tests_required/test_names/test_notes, requirement_refs, design_refs, estimate_days, on_critical_path.",
            "- Each acceptance_criteria item must be an object with:",
            "  - criterion: string",
            "  - verify: { type: command|outcome, value: <string>, expect: <string optional> }",
            "- verify.type: command has TWO purposes:",
            "  1. Test execution: 'turbo run test', 'npm run test' - MUST match tests manifest commands",
            "  2. Verification: 'ls', 'cat', 'curl', 'grep' - ANY shell command is OK",
            "- If verify.type is command and the value starts with 'turbo run test', 'npm run test', etc., it MUST match the tests manifest.",
            "- If verify.type is command for file/API checks (ls, cat, curl, grep), no manifest validation needed.",
            "- verify.type: outcome → Describe expected behavior without executing a command.",
            "- Ensure tests_required is a list (may be empty) and test_names is a list; if tests_required is non-empty, test_names must not be empty.",
            "- Every test_name must match a naming pattern in the tests manifest for the required test types (glob patterns; regex allowed with prefix re:).",
            "",
            f"Attempt {attempt} of {max_attempts}",
            f"Plan path: {plan_path}",
            "",
            "Validation errors:",
            *error_lines,
            "",
            "Tests manifest:",
            manifest_text,
            "",
            "Invalid tasks excerpt:",
            "```yaml",
            invalid_tasks_text,
            "```",
        ]
    )


def parse_repaired_payload(text: str) -> dict[str, Any] | None:
    return parse_plan_text(text)
