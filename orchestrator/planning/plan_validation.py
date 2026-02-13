from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatch
import re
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


def _is_test_command(value: str) -> bool:
    """Check if command is a test execution command (needs manifest validation)."""
    if not isinstance(value, str) or not value.strip():
        return False
    stripped = value.strip().lower()
    test_indicators = (
        "turbo run test",
        "npm run test",
        "yarn test",
        "pnpm test",
        "pytest",
        "jest",
        "vitest",
        "playwright",
        "cypress",
        "npm run test:",
        "yarn test:",
        "pnpm test:",
    )
    return any(stripped.startswith(indicator) for indicator in test_indicators)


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
        tests_required = task.get("tests_required")
        if not isinstance(tests_required, list):
            _add_error(errors, task_id, "tests_required", "must be a list (can be empty)")
            tests_required = []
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
                value_str = value.strip() if isinstance(value, str) else ""
                if not value_str:
                    _add_error(
                        errors,
                        task_id,
                        f"acceptance_criteria[{idx}].verify.value",
                        "must be a non-empty string",
                    )
                if vtype == "command" and tests_required and _is_test_command(value_str):
                    if not all_commands:
                        _add_error(
                            errors,
                            task_id,
                            f"acceptance_criteria[{idx}].verify.value",
                            "tests manifest commands not available",
                        )
                    elif not command_in_manifest(value_str, all_commands):
                        _add_error(
                            errors,
                            task_id,
                            f"acceptance_criteria[{idx}].verify.value",
                            "test command must match a tests manifest command",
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
    candidates = _pattern_match_candidates(value)
    if not candidates:
        return False
    for pattern in patterns:
        if not isinstance(pattern, str) or not pattern.strip():
            continue
        if pattern.startswith("re:"):
            try:
                expr = pattern[3:]
                if any(re.search(expr, candidate) for candidate in candidates):
                    return True
            except Exception:
                continue
        else:
            if any(fnmatch(candidate, pattern) for candidate in candidates):
                return True
    return False


def _pattern_match_candidates(value: str) -> list[str]:
    trimmed = value.strip()
    if not trimmed:
        return []
    candidates: set[str] = {trimmed}
    candidates.add(trimmed.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
    if "::" in trimmed:
        file_part = trimmed.split("::", 1)[0].strip()
        if file_part:
            candidates.add(file_part)
            candidates.add(file_part.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
    return sorted(candidates)


def normalize_plan(plan: dict[str, Any], manifest: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize plan shape and fill derived fields.

    This reduces token waste by fixing deterministic issues before hitting the
    Strategist repair loop (e.g., summary math, critical path consistency, and
    requirement coverage mapping).

    This function does NOT invent feature scope or acceptance criteria content.
    """

    if not isinstance(plan, dict):
        return plan

    updated: dict[str, Any] = dict(plan)

    updated["protocol_version"] = _coerce_number(updated.get("protocol_version"), default=1)

    artifact = updated.get("artifact")
    if not isinstance(artifact, dict):
        artifact = {}
    artifact = dict(artifact)
    _set_default_str(artifact, "id", "PLAN_STRATEGIST")
    _set_default_str(artifact, "filename", "PLAN_STRATEGIST.yaml")
    _set_default_str(artifact, "owner_agent", "Strategist")
    _set_default_str(artifact, "status", "draft")
    _set_default_str(artifact, "last_updated_utc", "TBD")
    updated["artifact"] = artifact

    inputs = updated.get("inputs")
    if not isinstance(inputs, dict):
        inputs = {}
    inputs = dict(inputs)
    _set_default_str(inputs, "design_spec", "DESIGN_ARCHITECT.yaml")
    _set_default_str(inputs, "prd_spec", "SPEC_ORACLE.yaml")
    updated["inputs"] = inputs

    tasks = updated.get("tasks")
    if not isinstance(tasks, list):
        return updated

    normalized_tasks: list[Any] = []
    for task in tasks:
        if not isinstance(task, dict):
            normalized_tasks.append(task)
            continue
        task_copy: dict[str, Any] = dict(task)
        _normalize_task_lists(
            task_copy,
            keys=[
                "depends_on",
                "blocked_by",
                "parallelizable_with",
                "tests_required",
                "test_names",
                "requirement_refs",
                "design_refs",
                "deliverables",
            ],
        )
        _normalize_acceptance_criteria(task_copy)
        task_copy["estimate_days"] = _coerce_estimate_days(task_copy.get("estimate_days"))
        normalized_tasks.append(task_copy)
    updated["tasks"] = normalized_tasks

    # Non-critical metadata sections: prefer empty lists over validation failure.
    for key in ("milestones", "work_streams", "blocked_tasks", "open_questions", "risks"):
        if not isinstance(updated.get(key), list):
            updated[key] = []

    task_id_set = {
        task.get("id")
        for task in normalized_tasks
        if isinstance(task, dict) and isinstance(task.get("id"), str) and task.get("id", "").strip()
    }
    updated["blocked_tasks"] = _normalize_blocked_tasks(updated.get("blocked_tasks"), task_id_set)
    updated["open_questions"] = _normalize_open_questions(updated.get("open_questions"))
    updated["risks"] = _normalize_risks(updated.get("risks"), normalized_tasks, task_id_set)

    updated["requirement_coverage"] = _compute_requirement_coverage(normalized_tasks)

    critical_path, on_critical_ids = _compute_critical_path(normalized_tasks)
    updated["critical_path"] = critical_path
    for task in normalized_tasks:
        if not isinstance(task, dict):
            continue
        task_id = task.get("id")
        if isinstance(task_id, str) and task_id.strip():
            task["on_critical_path"] = task_id in on_critical_ids

    summary = updated.get("summary")
    if not isinstance(summary, dict):
        summary = {}
    summary = dict(summary)
    summary.update(_compute_summary(normalized_tasks, critical_path, updated.get("blocked_tasks")))
    if not isinstance(summary.get("parallel_capacity"), str) or not summary.get("parallel_capacity", "").strip():
        summary["parallel_capacity"] = "TBD"
    updated["summary"] = summary

    return updated


def _set_default_str(obj: dict[str, Any], key: str, default: str) -> None:
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        obj[key] = default


def _normalize_blocked_tasks(value: Any, task_id_set: set[str]) -> list[dict[str, Any]]:
    blocked = value if isinstance(value, list) else []
    normalized: list[dict[str, Any]] = []
    for entry in blocked:
        if not isinstance(entry, dict):
            continue
        task_id = entry.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip():
            continue
        task_id = task_id.strip()
        if task_id not in task_id_set:
            continue
        entry_copy = dict(entry)
        entry_copy["task_id"] = task_id
        for key in ("blocked_by", "unblock_condition", "mitigation"):
            val = entry_copy.get(key)
            if not isinstance(val, str) or not val.strip():
                entry_copy[key] = "TBD"
        normalized.append(entry_copy)
    return normalized


def _normalize_open_questions(value: Any) -> list[dict[str, Any]]:
    questions = value if isinstance(value, list) else []
    normalized: list[dict[str, Any]] = []
    for entry in questions:
        if not isinstance(entry, dict):
            continue
        entry_copy = dict(entry)
        qid = entry_copy.get("id")
        question = entry_copy.get("question")
        if not isinstance(qid, str) or not qid.strip():
            continue
        if not isinstance(question, str) or not question.strip():
            continue

        priority = entry_copy.get("priority")
        if isinstance(priority, str):
            priority_norm = priority.strip().lower()
        else:
            priority_norm = ""
        if priority_norm in {"high", "medium", "low"}:
            entry_copy["priority"] = priority_norm
        elif priority_norm in {"critical", "urgent"}:
            entry_copy["priority"] = "high"
        else:
            entry_copy["priority"] = "medium"

        source = entry_copy.get("source")
        if not isinstance(source, str) or not source.strip():
            context = entry_copy.get("context")
            if isinstance(context, str) and context.strip():
                entry_copy["source"] = context.strip()
            else:
                entry_copy["source"] = "TBD"

        impact = entry_copy.get("impact")
        if not isinstance(impact, str) or not impact.strip():
            blocking = entry_copy.get("blocking")
            if isinstance(blocking, bool):
                entry_copy["impact"] = "blocking" if blocking else "non-blocking"
            else:
                entry_copy["impact"] = "TBD"

        proposed = entry_copy.get("proposed_resolution")
        if not isinstance(proposed, str) or not proposed.strip():
            proposed_answer = entry_copy.get("proposed_answer")
            if isinstance(proposed_answer, str) and proposed_answer.strip():
                entry_copy["proposed_resolution"] = proposed_answer.strip()
            else:
                entry_copy["proposed_resolution"] = "TBD"

        normalized.append(entry_copy)
    return normalized


def _normalize_risks(value: Any, tasks: list[Any], task_id_set: set[str]) -> list[dict[str, Any]]:
    risks = value if isinstance(value, list) else []
    ordered_task_ids = [
        task.get("id")
        for task in tasks
        if isinstance(task, dict) and isinstance(task.get("id"), str) and task.get("id", "").strip()
    ]
    fallback_task_id = ordered_task_ids[0] if ordered_task_ids else None
    normalized: list[dict[str, Any]] = []
    for entry in risks:
        if not isinstance(entry, dict):
            continue
        entry_copy = dict(entry)
        risk_text = entry_copy.get("risk")
        if not isinstance(risk_text, str) or not risk_text.strip():
            continue
        risk_text = risk_text.strip()

        entry_copy["probability"] = _coerce_level(entry_copy.get("probability"), default="medium")
        entry_copy["impact"] = _coerce_level(entry_copy.get("impact"), default="medium")

        mitigation = entry_copy.get("mitigation")
        if not isinstance(mitigation, str) or not mitigation.strip():
            entry_copy["mitigation"] = "TBD"

        task_id = entry_copy.get("task_id")
        task_id_norm = task_id.strip() if isinstance(task_id, str) else ""
        if task_id_norm and task_id_norm in task_id_set:
            entry_copy["task_id"] = task_id_norm
        else:
            inferred = _infer_task_id_for_risk(risk_text, tasks, task_id_set)
            chosen = inferred or fallback_task_id
            if not chosen or chosen not in task_id_set:
                continue
            entry_copy["task_id"] = chosen

        normalized.append(entry_copy)
    return normalized


def _coerce_level(value: Any, default: str) -> str:
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in {"high", "medium", "low"}:
            return norm
        if norm == "critical":
            return "high"
    return default


def _infer_task_id_for_risk(risk_text: str, tasks: list[Any], task_id_set: set[str]) -> str | None:
    text = risk_text.lower()
    keyword_sets: list[list[str]] = []
    if any(token in text for token in ("minio", "bucket", "object key", "presign", "presigned", "upload")):
        keyword_sets.append(["minio", "upload", "presign", "object", "bucket"])
    if any(token in text for token in ("websocket", "socket.io", "socket", "/ws", "ws ")):
        keyword_sets.append(["websocket", "socket", "ws", "realtime", "message"])
    if any(token in text for token in ("proxy", "tls", "vps", "reverse proxy", "caddy", "nginx", "traefik")):
        keyword_sets.append(["proxy", "tls", "caddy", "nginx", "traefik", "deploy", "compose", "docker"])
    if any(token in text for token in ("off-platform", "retention", "message", "messaging")):
        keyword_sets.append(["message", "messaging", "chat", "notification", "realtime"])

    for keywords in keyword_sets:
        task_id = _find_task_id_by_keywords(tasks, keywords)
        if task_id and task_id in task_id_set:
            return task_id
    return None


def _find_task_id_by_keywords(tasks: list[Any], keywords: list[str]) -> str | None:
    if not keywords:
        return None
    for task in tasks:
        if not isinstance(task, dict):
            continue
        task_id = task.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            continue
        title = task.get("title")
        description = task.get("description")
        haystack = f"{title or ''}\n{description or ''}".lower()
        if any(keyword in haystack for keyword in keywords):
            return task_id.strip()
    return None


def _coerce_number(value: Any, default: float | int) -> float | int:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return default
        try:
            parsed = float(text)
        except ValueError:
            return default
        if parsed.is_integer():
            return int(parsed)
        return parsed
    return default


def _coerce_estimate_days(value: Any) -> float:
    allowed = (0.25, 0.5, 1.0, 2.0)
    if isinstance(value, (int, float)) and float(value) in allowed:
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if text:
            try:
                parsed = float(text)
                if parsed in allowed:
                    return float(parsed)
                return min(allowed, key=lambda candidate: (abs(candidate - parsed), candidate))
            except ValueError:
                pass
    # Default to a safe, common estimate when missing/invalid.
    return 0.5


def _coerce_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "yes", "1"}:
            return True
        if normalized in {"false", "no", "0"}:
            return False
    return None


def _normalize_task_lists(task: dict[str, Any], keys: list[str]) -> None:
    for key in keys:
        value = task.get(key)
        if value is None:
            task[key] = []
            continue
        if isinstance(value, str):
            parts = [part.strip() for part in value.split(",")] if "," in value else [value.strip()]
            task[key] = [part for part in parts if part]
            continue
        if isinstance(value, list):
            cleaned: list[str] = []
            for item in value:
                if item is None:
                    continue
                text = str(item).strip()
                if text:
                    cleaned.append(text)
            task[key] = cleaned
            continue
        task[key] = []


def _normalize_acceptance_criteria(task: dict[str, Any]) -> None:
    value = task.get("acceptance_criteria")
    if not isinstance(value, list):
        return

    normalized: list[Any] = []
    for entry in value:
        if isinstance(entry, dict):
            normalized.append(entry)
            continue
        if isinstance(entry, str):
            criterion = entry.strip()
            if not criterion:
                continue
            normalized.append(
                {
                    "criterion": criterion,
                    "verify": {"type": "outcome", "value": criterion},
                }
            )
            continue
    if normalized:
        task["acceptance_criteria"] = normalized


def _compute_requirement_coverage(tasks: list[Any]) -> list[dict[str, Any]]:
    coverage: dict[str, set[str]] = {}
    for task in tasks:
        if not isinstance(task, dict):
            continue
        task_id = task.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            continue
        requirement_refs = task.get("requirement_refs")
        if not isinstance(requirement_refs, list):
            continue
        for ref in requirement_refs:
            if not isinstance(ref, str) or not ref.strip():
                continue
            key = ref.strip()
            coverage.setdefault(key, set()).add(task_id)
    entries: list[dict[str, Any]] = []
    for requirement_id in sorted(coverage):
        entries.append(
            {
                "requirement_id": requirement_id,
                "covered_by_tasks": sorted(coverage[requirement_id]),
                "status": "covered",
            }
        )
    return entries


def _compute_critical_path(tasks: list[Any]) -> tuple[list[dict[str, Any]], set[str]]:
    tasks_by_id: dict[str, dict[str, Any]] = {}
    estimates: dict[str, float] = {}

    for task in tasks:
        if not isinstance(task, dict):
            continue
        task_id = task.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            continue
        tasks_by_id[task_id] = task
        estimates[task_id] = _as_float(task.get("estimate_days"))

    if not tasks_by_id:
        return [], set()

    graph: dict[str, list[str]] = {}
    for task_id, task in tasks_by_id.items():
        deps = task.get("depends_on") or []
        if not isinstance(deps, list):
            deps = []
        graph[task_id] = [
            dep
            for dep in deps
            if isinstance(dep, str) and dep.strip() and dep in tasks_by_id and dep != task_id
        ]

    if _detect_cycles(graph):
        return [], set()

    memo: dict[str, tuple[float, str | None]] = {}

    def best_end_at(node: str) -> tuple[float, str | None]:
        if node in memo:
            return memo[node]
        best_prev: str | None = None
        best_prev_value = 0.0
        for dep in sorted(graph.get(node, [])):
            dep_value, _ = best_end_at(dep)
            if dep_value > best_prev_value or (dep_value == best_prev_value and (best_prev is None or dep < best_prev)):
                best_prev = dep
                best_prev_value = dep_value
        total = best_prev_value + estimates.get(node, 0.0)
        memo[node] = (total, best_prev)
        return memo[node]

    best_total = -1.0
    best_node: str | None = None
    for node in sorted(tasks_by_id):
        total, _ = best_end_at(node)
        if total > best_total or (total == best_total and (best_node is None or node < best_node)):
            best_total = total
            best_node = node

    if best_node is None:
        return [], set()

    path: list[str] = []
    current: str | None = best_node
    while current:
        path.append(current)
        _total, prev = memo.get(current, (0.0, None))
        current = prev
    path.reverse()

    cumulative = 0.0
    critical_entries: list[dict[str, Any]] = []
    for task_id in path:
        cumulative += estimates.get(task_id, 0.0)
        critical_entries.append({"task_id": task_id, "cumulative_days": cumulative})

    return critical_entries, set(path)


def _compute_summary(tasks: list[Any], critical_path: list[Any], blocked_tasks: Any) -> dict[str, float | int]:
    task_dicts = [
        task
        for task in tasks
        if isinstance(task, dict) and isinstance(task.get("id"), str) and task.get("id", "").strip()
    ]
    total_tasks = len(task_dicts)
    total_estimated_days = sum(_as_float(task.get("estimate_days")) for task in task_dicts)

    critical_path_days = 0.0
    if critical_path:
        last = critical_path[-1]
        if isinstance(last, dict):
            critical_path_days = _as_float(last.get("cumulative_days"))

    blocked_count = len(blocked_tasks) if isinstance(blocked_tasks, list) else 0
    high_risk_tasks = sum(1 for task in task_dicts if str(task.get("risk_level", "")).strip().lower() == "high")

    return {
        "total_tasks": total_tasks,
        "total_estimated_days": total_estimated_days,
        "critical_path_days": critical_path_days,
        "blocked_tasks": blocked_count,
        "high_risk_tasks": high_risk_tasks,
    }


def _as_float(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return 0.0
    return 0.0
