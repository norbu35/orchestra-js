from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatch
from typing import Any, Iterable

from planning.tests_manifest import (
    command_in_manifest,
    manifest_commands_by_type,
    manifest_naming_by_type,
)


@dataclass(frozen=True)
class PlanValidationError:
    task_id: str
    field: str
    message: str


def validate_plan(plan: dict[str, Any], manifest: dict[str, Any] | None) -> list[PlanValidationError]:
    errors: list[PlanValidationError] = []

    if not isinstance(plan, dict):
        errors.append(PlanValidationError(task_id="", field="plan", message="plan must be a mapping"))
        return errors

    _validate_top_level(plan, errors)

    tasks = plan.get("tasks")
    if not isinstance(tasks, list):
        errors.append(PlanValidationError(task_id="", field="tasks", message="tasks must be a list"))
        return errors

    commands_by_type = manifest_commands_by_type(manifest)
    naming_by_type = manifest_naming_by_type(manifest)
    all_commands = [cmd for cmds in commands_by_type.values() for cmd in cmds]
    allowed_types = {"unit", "integration", "e2e"}
    allowed_areas = {"setup", "data", "backend", "frontend", "integration", "testing", "docs", "infra"}
    allowed_complexity = {"low", "medium", "high"}
    allowed_risk = {"low", "medium", "high"}
    allowed_status = {"covered", "partial", "not_covered"}
    allowed_estimates = {0.25, 0.5, 1, 2}

    task_ids: list[str] = []
    seen_ids: set[str] = set()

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
            if task_id in seen_ids:
                _add_error(errors, task_id, "id", "duplicate task id")
            else:
                seen_ids.add(task_id)
                task_ids.append(task_id)

        title = task.get("title")
        if not isinstance(title, str) or not title.strip():
            _add_error(errors, task_id, "title", "must be a non-empty string")

        area = task.get("area")
        if not isinstance(area, str) or area not in allowed_areas:
            _add_error(
                errors,
                task_id,
                "area",
                f"must be one of {', '.join(sorted(allowed_areas))}",
            )

        description = task.get("description")
        if not isinstance(description, str) or not description.strip():
            _add_error(errors, task_id, "description", "must be a non-empty string")

        requirement_refs = task.get("requirement_refs")
        if not isinstance(requirement_refs, list) or not requirement_refs:
            _add_error(errors, task_id, "requirement_refs", "must be a non-empty list")
        else:
            for idx, ref in enumerate(requirement_refs):
                if not isinstance(ref, str) or not ref.strip():
                    _add_error(errors, task_id, f"requirement_refs[{idx}]", "must be a non-empty string")

        design_refs = task.get("design_refs")
        if not isinstance(design_refs, list) or not design_refs:
            _add_error(errors, task_id, "design_refs", "must be a non-empty list")
        else:
            for idx, ref in enumerate(design_refs):
                if not isinstance(ref, str) or not ref.strip():
                    _add_error(errors, task_id, f"design_refs[{idx}]", "must be a non-empty string")

        depends_on = task.get("depends_on")
        if depends_on is None:
            depends_on = []
        if not isinstance(depends_on, list):
            _add_error(errors, task_id, "depends_on", "must be a list (can be empty)")
            depends_on = []
        else:
            for idx, dep in enumerate(depends_on):
                if not isinstance(dep, str) or not dep.strip():
                    _add_error(errors, task_id, f"depends_on[{idx}]", "must be a non-empty string")
                elif dep == task_id:
                    _add_error(errors, task_id, "depends_on", "cannot depend on itself")

        blocked_by = task.get("blocked_by")
        if blocked_by is None:
            blocked_by = []
        if not isinstance(blocked_by, list):
            _add_error(errors, task_id, "blocked_by", "must be a list (can be empty)")

        parallelizable_with = task.get("parallelizable_with")
        if parallelizable_with is not None and not isinstance(parallelizable_with, list):
            _add_error(errors, task_id, "parallelizable_with", "must be a list (can be empty)")

        estimate_days = task.get("estimate_days")
        if not isinstance(estimate_days, (int, float)):
            _add_error(errors, task_id, "estimate_days", "must be a number")
        elif float(estimate_days) not in allowed_estimates:
            _add_error(errors, task_id, "estimate_days", "must be one of 0.25, 0.5, 1, 2")

        complexity = task.get("complexity")
        if not isinstance(complexity, str) or complexity not in allowed_complexity:
            _add_error(errors, task_id, "complexity", "must be low, medium, or high")

        risk_level = task.get("risk_level")
        if not isinstance(risk_level, str) or risk_level not in allowed_risk:
            _add_error(errors, task_id, "risk_level", "must be low, medium, or high")

        on_critical_path = task.get("on_critical_path")
        if not isinstance(on_critical_path, bool):
            _add_error(errors, task_id, "on_critical_path", "must be true or false")

        deliverables = task.get("deliverables")
        if deliverables is None:
            deliverables = []
        if not isinstance(deliverables, list):
            _add_error(errors, task_id, "deliverables", "must be a list (can be empty)")
        else:
            for idx, item in enumerate(deliverables):
                if not isinstance(item, str) or not item.strip():
                    _add_error(errors, task_id, f"deliverables[{idx}]", "must be a non-empty string")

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
        if not tests_required and test_names:
            _add_error(errors, task_id, "test_names", "must be empty when tests_required is empty")

        for test_type in tests_required:
            commands = commands_by_type.get(test_type, [])
            if not commands:
                _add_error(
                    errors,
                    task_id,
                    "tests_required",
                    f"tests manifest missing commands for {test_type}",
                )
            patterns = naming_by_type.get(test_type, [])
            if not patterns:
                _add_error(
                    errors,
                    task_id,
                    "test_names",
                    f"tests manifest missing naming patterns for {test_type}",
                )

        if tests_required and test_names:
            required_patterns: list[str] = []
            for test_type in tests_required:
                required_patterns.extend(naming_by_type.get(test_type, []))
            for idx, name in enumerate(test_names):
                if not isinstance(name, str) or not name.strip():
                    _add_error(errors, task_id, f"test_names[{idx}]", "must be a non-empty string")
                    continue
                if required_patterns and not _match_any_pattern(name, required_patterns):
                    _add_error(
                        errors,
                        task_id,
                        f"test_names[{idx}]",
                        "must match a naming pattern from tests manifest",
                    )

    _validate_dependencies(tasks, task_ids, errors)
    _validate_milestones(plan, task_ids, errors)
    _validate_work_streams(plan, task_ids, errors)
    _validate_critical_path(plan, task_ids, tasks, errors)
    _validate_blocked_tasks(plan, task_ids, errors)
    _validate_open_questions(plan, errors)
    _validate_risks(plan, task_ids, errors)
    _validate_requirement_coverage(plan, tasks, task_ids, allowed_status, errors)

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


def _validate_top_level(plan: dict[str, Any], errors: list[PlanValidationError]) -> None:
    required = {
        "protocol_version",
        "artifact",
        "inputs",
        "summary",
        "milestones",
        "tasks",
        "work_streams",
        "critical_path",
        "blocked_tasks",
        "open_questions",
        "risks",
        "requirement_coverage",
    }
    for key in required:
        if key not in plan:
            _add_error(errors, "", key, "missing required top-level key")

    protocol_version = plan.get("protocol_version")
    if not isinstance(protocol_version, (int, float)):
        _add_error(errors, "", "protocol_version", "must be a number")

    artifact = plan.get("artifact")
    if not isinstance(artifact, dict):
        _add_error(errors, "", "artifact", "must be an object")
    else:
        for key in ("id", "filename", "owner_agent", "status", "last_updated_utc"):
            value = artifact.get(key)
            if not isinstance(value, str) or not value.strip():
                _add_error(errors, "", f"artifact.{key}", "must be a non-empty string")

    inputs = plan.get("inputs")
    if not isinstance(inputs, dict):
        _add_error(errors, "", "inputs", "must be an object")
    else:
        for key in ("design_spec", "prd_spec"):
            value = inputs.get(key)
            if not isinstance(value, str) or not value.strip():
                _add_error(errors, "", f"inputs.{key}", "must be a non-empty string")

    summary = plan.get("summary")
    if not isinstance(summary, dict):
        _add_error(errors, "", "summary", "must be an object")
    else:
        for key in ("total_tasks", "total_estimated_days", "critical_path_days", "blocked_tasks", "high_risk_tasks"):
            value = summary.get(key)
            if not isinstance(value, (int, float)):
                _add_error(errors, "", f"summary.{key}", "must be a number")
        parallel_capacity = summary.get("parallel_capacity")
        if not isinstance(parallel_capacity, str) or not parallel_capacity.strip():
            _add_error(errors, "", "summary.parallel_capacity", "must be a non-empty string")


def _validate_dependencies(tasks: list[Any], task_ids: list[str], errors: list[PlanValidationError]) -> None:
    task_id_set = set(task_ids)
    graph: dict[str, list[str]] = {}
    for task in tasks:
        if not isinstance(task, dict):
            continue
        task_id = task.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            continue
        deps = task.get("depends_on") or []
        if isinstance(deps, list):
            for dep in deps:
                if isinstance(dep, str) and dep.strip() and dep not in task_id_set:
                    _add_error(errors, task_id, "depends_on", f"unknown dependency: {dep}")
            graph[task_id] = [dep for dep in deps if isinstance(dep, str) and dep in task_id_set]
        else:
            graph[task_id] = []

    cycle_nodes = _detect_cycles(graph)
    for node in sorted(cycle_nodes):
        _add_error(errors, node, "depends_on", "dependency cycle detected")


def _detect_cycles(graph: dict[str, list[str]]) -> set[str]:
    visited: set[str] = set()
    stack: list[str] = []
    in_cycle: set[str] = set()

    def visit(node: str) -> None:
        if node in visited:
            return
        if node in stack:
            idx = stack.index(node)
            in_cycle.update(stack[idx:])
            return
        stack.append(node)
        for dep in graph.get(node, []):
            visit(dep)
        stack.pop()
        visited.add(node)

    for node in graph:
        visit(node)
    return in_cycle


def _validate_milestones(plan: dict[str, Any], task_ids: list[str], errors: list[PlanValidationError]) -> None:
    milestones = plan.get("milestones")
    if not isinstance(milestones, list):
        _add_error(errors, "", "milestones", "must be a list")
        return
    task_id_set = set(task_ids)
    for idx, milestone in enumerate(milestones):
        if not isinstance(milestone, dict):
            _add_error(errors, "", f"milestones[{idx}]", "must be an object")
            continue
        for key in ("id", "name", "description"):
            value = milestone.get(key)
            if not isinstance(value, str) or not value.strip():
                _add_error(errors, "", f"milestones[{idx}].{key}", "must be a non-empty string")
        exit_criteria = milestone.get("exit_criteria")
        if not isinstance(exit_criteria, list):
            _add_error(errors, "", f"milestones[{idx}].exit_criteria", "must be a list")
        else:
            for eidx, item in enumerate(exit_criteria):
                if not isinstance(item, str) or not item.strip():
                    _add_error(errors, "", f"milestones[{idx}].exit_criteria[{eidx}]", "must be a non-empty string")
        estimate = milestone.get("estimated_completion_days")
        if not isinstance(estimate, (int, float)):
            _add_error(errors, "", f"milestones[{idx}].estimated_completion_days", "must be a number")
        tasks = milestone.get("tasks")
        if not isinstance(tasks, list):
            _add_error(errors, "", f"milestones[{idx}].tasks", "must be a list")
        else:
            for tid in tasks:
                if not isinstance(tid, str) or not tid.strip():
                    _add_error(errors, "", f"milestones[{idx}].tasks", "must contain task ids")
                elif tid not in task_id_set:
                    _add_error(errors, "", f"milestones[{idx}].tasks", f"unknown task id: {tid}")


def _validate_work_streams(plan: dict[str, Any], task_ids: list[str], errors: list[PlanValidationError]) -> None:
    streams = plan.get("work_streams")
    if not isinstance(streams, list):
        _add_error(errors, "", "work_streams", "must be a list")
        return
    task_id_set = set(task_ids)
    for idx, stream in enumerate(streams):
        if not isinstance(stream, dict):
            _add_error(errors, "", f"work_streams[{idx}]", "must be an object")
            continue
        name = stream.get("name")
        if not isinstance(name, str) or not name.strip():
            _add_error(errors, "", f"work_streams[{idx}].name", "must be a non-empty string")
        tasks = stream.get("tasks")
        if not isinstance(tasks, list):
            _add_error(errors, "", f"work_streams[{idx}].tasks", "must be a list")
        else:
            for tid in tasks:
                if not isinstance(tid, str) or not tid.strip():
                    _add_error(errors, "", f"work_streams[{idx}].tasks", "must contain task ids")
                elif tid not in task_id_set:
                    _add_error(errors, "", f"work_streams[{idx}].tasks", f"unknown task id: {tid}")
        can_parallelize = stream.get("can_parallelize")
        if not isinstance(can_parallelize, bool):
            _add_error(errors, "", f"work_streams[{idx}].can_parallelize", "must be true or false")


def _validate_critical_path(
    plan: dict[str, Any],
    task_ids: list[str],
    tasks: list[Any],
    errors: list[PlanValidationError],
) -> None:
    critical_path = plan.get("critical_path")
    if not isinstance(critical_path, list):
        _add_error(errors, "", "critical_path", "must be a list")
        return
    task_id_set = set(task_ids)
    cp_task_ids: set[str] = set()
    last_days: float | None = None
    for idx, entry in enumerate(critical_path):
        if not isinstance(entry, dict):
            _add_error(errors, "", f"critical_path[{idx}]", "must be an object")
            continue
        task_id = entry.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip():
            _add_error(errors, "", f"critical_path[{idx}].task_id", "must be a non-empty string")
        elif task_id not in task_id_set:
            _add_error(errors, "", f"critical_path[{idx}].task_id", f"unknown task id: {task_id}")
        else:
            cp_task_ids.add(task_id)
        cumulative = entry.get("cumulative_days")
        if not isinstance(cumulative, (int, float)):
            _add_error(errors, "", f"critical_path[{idx}].cumulative_days", "must be a number")
        else:
            if last_days is not None and float(cumulative) < last_days:
                _add_error(errors, "", f"critical_path[{idx}].cumulative_days", "must be non-decreasing")
            last_days = float(cumulative)

    for task in tasks:
        if not isinstance(task, dict):
            continue
        task_id = task.get("id")
        if not isinstance(task_id, str):
            continue
        on_critical = task.get("on_critical_path")
        if on_critical and task_id not in cp_task_ids:
            _add_error(errors, task_id, "on_critical_path", "task marked critical but missing from critical_path")
        if not on_critical and task_id in cp_task_ids:
            _add_error(errors, task_id, "on_critical_path", "task in critical_path must set on_critical_path true")


def _validate_blocked_tasks(plan: dict[str, Any], task_ids: list[str], errors: list[PlanValidationError]) -> None:
    blocked_tasks = plan.get("blocked_tasks")
    if not isinstance(blocked_tasks, list):
        _add_error(errors, "", "blocked_tasks", "must be a list")
        return
    task_id_set = set(task_ids)
    for idx, entry in enumerate(blocked_tasks):
        if not isinstance(entry, dict):
            _add_error(errors, "", f"blocked_tasks[{idx}]", "must be an object")
            continue
        task_id = entry.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip():
            _add_error(errors, "", f"blocked_tasks[{idx}].task_id", "must be a non-empty string")
        elif task_id not in task_id_set:
            _add_error(errors, "", f"blocked_tasks[{idx}].task_id", f"unknown task id: {task_id}")
        for key in ("blocked_by", "unblock_condition", "mitigation"):
            value = entry.get(key)
            if not isinstance(value, str) or not value.strip():
                _add_error(errors, "", f"blocked_tasks[{idx}].{key}", "must be a non-empty string")


def _validate_open_questions(plan: dict[str, Any], errors: list[PlanValidationError]) -> None:
    questions = plan.get("open_questions")
    if not isinstance(questions, list):
        _add_error(errors, "", "open_questions", "must be a list")
        return
    for idx, entry in enumerate(questions):
        if not isinstance(entry, dict):
            _add_error(errors, "", f"open_questions[{idx}]", "must be an object")
            continue
        for key in ("id", "question", "source", "impact", "priority", "proposed_resolution"):
            value = entry.get(key)
            if not isinstance(value, str) or not value.strip():
                _add_error(errors, "", f"open_questions[{idx}].{key}", "must be a non-empty string")
        priority = entry.get("priority")
        if isinstance(priority, str) and priority not in {"high", "medium", "low"}:
            _add_error(errors, "", f"open_questions[{idx}].priority", "must be high, medium, or low")


def _validate_risks(plan: dict[str, Any], task_ids: list[str], errors: list[PlanValidationError]) -> None:
    risks = plan.get("risks")
    if not isinstance(risks, list):
        _add_error(errors, "", "risks", "must be a list")
        return
    task_id_set = set(task_ids)
    for idx, entry in enumerate(risks):
        if not isinstance(entry, dict):
            _add_error(errors, "", f"risks[{idx}]", "must be an object")
            continue
        task_id = entry.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip():
            _add_error(errors, "", f"risks[{idx}].task_id", "must be a non-empty string")
        elif task_id not in task_id_set:
            _add_error(errors, "", f"risks[{idx}].task_id", f"unknown task id: {task_id}")
        risk = entry.get("risk")
        if not isinstance(risk, str) or not risk.strip():
            _add_error(errors, "", f"risks[{idx}].risk", "must be a non-empty string")
        for key in ("probability", "impact", "mitigation"):
            value = entry.get(key)
            if not isinstance(value, str) or not value.strip():
                _add_error(errors, "", f"risks[{idx}].{key}", "must be a non-empty string")
        probability = entry.get("probability")
        impact = entry.get("impact")
        if isinstance(probability, str) and probability not in {"high", "medium", "low"}:
            _add_error(errors, "", f"risks[{idx}].probability", "must be high, medium, or low")
        if isinstance(impact, str) and impact not in {"high", "medium", "low"}:
            _add_error(errors, "", f"risks[{idx}].impact", "must be high, medium, or low")


def _validate_requirement_coverage(
    plan: dict[str, Any],
    tasks: list[Any],
    task_ids: list[str],
    allowed_status: set[str],
    errors: list[PlanValidationError],
) -> None:
    coverage = plan.get("requirement_coverage")
    if not isinstance(coverage, list):
        _add_error(errors, "", "requirement_coverage", "must be a list")
        return
    task_id_set = set(task_ids)
    coverage_map: dict[str, set[str]] = {}
    for idx, entry in enumerate(coverage):
        if not isinstance(entry, dict):
            _add_error(errors, "", f"requirement_coverage[{idx}]", "must be an object")
            continue
        requirement_id = entry.get("requirement_id")
        if not isinstance(requirement_id, str) or not requirement_id.strip():
            _add_error(errors, "", f"requirement_coverage[{idx}].requirement_id", "must be a non-empty string")
            continue
        status = entry.get("status")
        if not isinstance(status, str) or status not in allowed_status:
            _add_error(
                errors,
                "",
                f"requirement_coverage[{idx}].status",
                "must be covered, partial, or not_covered",
            )
        covered_by = entry.get("covered_by_tasks")
        if not isinstance(covered_by, list):
            _add_error(errors, "", f"requirement_coverage[{idx}].covered_by_tasks", "must be a list")
            covered_by = []
        else:
            for tid in covered_by:
                if not isinstance(tid, str) or not tid.strip():
                    _add_error(errors, "", f"requirement_coverage[{idx}].covered_by_tasks", "must contain task ids")
                elif tid not in task_id_set:
                    _add_error(
                        errors,
                        "",
                        f"requirement_coverage[{idx}].covered_by_tasks",
                        f"unknown task id: {tid}",
                    )
        coverage_map[requirement_id] = {tid for tid in covered_by if isinstance(tid, str)}

    for task in tasks:
        if not isinstance(task, dict):
            continue
        task_id = task.get("id")
        requirement_refs = task.get("requirement_refs")
        if not isinstance(requirement_refs, list):
            continue
        for req in requirement_refs:
            if not isinstance(req, str) or not req.strip():
                continue
            if req not in coverage_map:
                _add_error(errors, task_id or "", "requirement_refs", f"missing coverage for requirement {req}")
            elif task_id and task_id not in coverage_map.get(req, set()):
                _add_error(
                    errors,
                    task_id,
                    "requirement_refs",
                    f"task not listed under requirement_coverage for {req}",
                )


def _match_any_pattern(value: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        if not isinstance(pattern, str) or not pattern.strip():
            continue
        if pattern.startswith("re:"):
            try:
                import re

                if re.search(pattern[3:], value):
                    return True
            except re.error:
                continue
        else:
            if fnmatch(value, pattern):
                return True
    return False
