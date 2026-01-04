from __future__ import annotations

from pathlib import Path
from typing import Any

from engine.state_machine import Phase


def build_prompt(
    phase: Phase,
    task: dict[str, Any],
    artifacts_dir: Path,
    project_root: Path,
    workspace_dir: Path,
    tests_dir: Path,
    docs_dir: Path,
    extra_context: str | None = None,
) -> str:
    task_id = task.get("id", "")
    title = task.get("title", "") or task.get("payload", {}).get("title", "")
    description = task.get("description", "") or task.get("payload", {}).get("description", "")
    area = task.get("area", "") or task.get("payload", {}).get("area", "")
    depends_on = task.get("depends_on", []) or task.get("payload", {}).get("depends_on", [])
    acceptance = task.get("acceptance_criteria", []) or task.get("payload", {}).get("acceptance_criteria", [])
    tests_required = task.get("tests_required", []) or task.get("payload", {}).get("tests_required", [])
    test_names = task.get("test_names", []) or task.get("payload", {}).get("test_names", [])
    test_notes = task.get("test_notes", "") or task.get("payload", {}).get("test_notes", "")

    artifact_file = {
        Phase.IMPLEMENT: "RESULT_ARTISAN.yaml",
        Phase.REVIEW: "REVIEW_INQUISITOR.yaml",
        Phase.PATCH: "PATCH_SURGEON.yaml",
        Phase.QA: "QA_SABATEUR.yaml",
        Phase.DOCS: "DOCS_SCRIBE.yaml",
        Phase.INTEGRATE: "INTEGRATION_MEDIATOR.yaml",
    }[phase]
    artifact_file_display = str((artifacts_dir / task_id / artifact_file).resolve())

    workspace_dir_display = str(workspace_dir.resolve())
    tests_dir_display = str(tests_dir.resolve())
    docs_dir_display = str(docs_dir.resolve())
    header = [
        f"You are {phase_agent(phase)}.",
        "Follow your agent instructions and write the required artifact YAML file.",
        f"Artifact file: {artifact_file_display}",
        f"Project root: {str(project_root.resolve())}",
        f"Workspace directory: {workspace_dir_display}",
        f"Tests directory: {tests_dir_display}",
        f"Docs directory: {docs_dir_display}",
        "",
        f"Task ID: {task_id}",
        f"Title: {title}",
        f"Area: {area}",
        f"Description: {description}",
        f"Depends on: {', '.join(depends_on) if depends_on else ''}",
        "Acceptance criteria:",
        *_format_acceptance(acceptance),
    ]
    if tests_required:
        header.extend(["", "Tests required:", *[f"- {t}" for t in tests_required]])
    if test_names:
        header.extend(["", "Test names/patterns:", *[f"- {t}" for t in test_names]])
    if test_notes:
        header.extend(["", f"Test notes: {test_notes}"])

    phase_hint = {
        Phase.IMPLEMENT: "Implement the task and write RESULT_ARTISAN.yaml.",
        Phase.REVIEW: "Review the implementation and write REVIEW_INQUISITOR.yaml.",
        Phase.PATCH: "Apply fixes from the review and write PATCH_SURGEON.yaml.",
        Phase.QA: "Test the changes and write QA_SABATEUR.yaml.",
        Phase.DOCS: "Update project documentation and write DOCS_SCRIBE.yaml with a brief summary.",
        Phase.INTEGRATE: "Resolve merge conflicts and write INTEGRATION_INTEGRATOR.yaml.",
    }

    sections = list(header)
    if extra_context:
        sections.extend(["", extra_context])
    sections.extend(["", phase_hint[phase]])
    return "\n".join(sections)


def phase_agent(phase: Phase) -> str:
    return {
        Phase.IMPLEMENT: "ARTISAN",
        Phase.REVIEW: "INQUISITOR",
        Phase.PATCH: "SURGEON",
        Phase.QA: "SABATEUR",
        Phase.DOCS: "SCRIBE",
        Phase.INTEGRATE: "MEDIATOR",
    }[phase]


def _rel_or_abs(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except Exception:
        return str(path)


def _format_acceptance(acceptance: Any) -> list[str]:
    lines: list[str] = []
    if not isinstance(acceptance, list):
        return lines
    for item in acceptance:
        if isinstance(item, dict):
            criterion = item.get("criterion") or item.get("text") or ""
            if criterion:
                lines.append(f"- {criterion}")
            verify = item.get("verify")
            if isinstance(verify, dict):
                vtype = verify.get("type")
                value = verify.get("value")
                expect = verify.get("expect")
                if vtype or value or expect:
                    parts = [str(p) for p in [vtype, value, expect] if p]
                    lines.append(f"  verify: {' | '.join(parts)}")
        else:
            lines.append(f"- {item}")
    return lines