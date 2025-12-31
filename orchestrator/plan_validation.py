from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from tests_manifest import command_in_manifest, manifest_commands_by_type


@dataclass(frozen=True)
class PlanValidationError:
    task_id: str
    field: str
    message: str


def validate_plan(plan: dict[str, Any], manifest: dict[str, Any] | None) -> list[PlanValidationError]:
    errors: list[PlanValidationError] = []
    tasks = plan.get("tasks")
    if not isinstance(tasks, list):
        errors.append(PlanValidationError(task_id="", field="tasks", message="tasks must be a list"))
        return errors

    commands_by_type = manifest_commands_by_type(manifest)
    all_commands = [cmd for cmds in commands_by_type.values() for cmd in cmds]
    allowed_types = {"unit", "integration", "e2e"}

    for task in tasks:
        if not isinstance(task, dict):
            _add_error(errors, "<unknown>", "task", "task entry must be a mapping")
            continue
        task_id_value = task.get("id")
        if not isinstance(task_id_value, str) or not task_id_value.strip():
            _add_error(errors, "<unknown>", "id", "must be a non-empty string")
            task_id = "<missing>"
        else:
            task_id = task_id_value.strip()

        acceptance = task.get("acceptance_criteria")
        if not isinstance(acceptance, list) or not acceptance:
            _add_error(errors, task_id, "acceptance_criteria", "must be a non-empty list")
        else:
            for idx, item in enumerate(acceptance):
                if not isinstance(item, dict):
                    _add_error(errors, task_id, f"acceptance_criteria[{idx}]", "must be an object with criterion/verify")
                    continue
                criterion = item.get("criterion")
                if not isinstance(criterion, str) or not criterion.strip():
                    _add_error(errors, task_id, f"acceptance_criteria[{idx}].criterion", "must be a non-empty string")
                verify = item.get("verify")
                if not isinstance(verify, dict):
                    _add_error(errors, task_id, f"acceptance_criteria[{idx}].verify", "must be an object")
                    continue
                vtype = verify.get("type")
                if vtype not in {"command", "outcome"}:
                    _add_error(
                        errors,
                        task_id,
                        f"acceptance_criteria[{idx}].verify.type",
                        "must be 'command' or 'outcome'",
                    )
                value = verify.get("value")
                if not isinstance(value, str) or not value.strip():
                    _add_error(
                        errors,
                        task_id,
                        f"acceptance_criteria[{idx}].verify.value",
                        "must be a non-empty string",
                    )
                if vtype == "command":
                    if not all_commands:
                        _add_error(
                            errors,
                            task_id,
                            f"acceptance_criteria[{idx}].verify.value",
                            "tests manifest commands not available",
                        )
                    elif not command_in_manifest(value, all_commands):
                        _add_error(
                            errors,
                            task_id,
                            f"acceptance_criteria[{idx}].verify.value",
                            "command must start with a tests manifest command",
                        )

        tests_required = task.get("tests_required")
        if not isinstance(tests_required, list):
            _add_error(errors, task_id, "tests_required", "must be a list (can be empty)")
            tests_required = []
        else:
            invalid = [t for t in tests_required if t not in allowed_types]
            if invalid:
                _add_error(
                    errors,
                    task_id,
                    "tests_required",
                    f"invalid values: {', '.join(invalid)}",
                )

        test_names = task.get("test_names")
        if not isinstance(test_names, list):
            _add_error(errors, task_id, "test_names", "must be a list (can be empty)")
            test_names = []

        if tests_required and not test_names:
            _add_error(errors, task_id, "test_names", "required when tests_required is non-empty")

        for test_type in tests_required:
            commands = commands_by_type.get(test_type, [])
            if not commands:
                _add_error(
                    errors,
                    task_id,
                    "tests_required",
                    f"tests manifest missing commands for {test_type}",
                )

    return errors


def format_plan_errors(errors: Iterable[PlanValidationError]) -> str:
    errors_list = list(errors)
    if not errors_list:
        return "plan validation failed"
    lines = ["plan validation failed:"]
    for err in errors_list:
        task_id = err.task_id or "<unknown>"
        field = err.field or ""
        message = err.message or ""
        lines.append(f"- {task_id}: {field} {message}".strip())
    return "\n".join(lines)


def _add_error(errors: list[PlanValidationError], task_id: str, field: str, message: str) -> None:
    errors.append(PlanValidationError(task_id=task_id, field=field, message=message))
