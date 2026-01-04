from __future__ import annotations

import subprocess
import yaml
from pathlib import Path
from typing import Any

from engine.state_machine import Phase
from planning.tests_manifest import (
    load_tests_manifest,
    manifest_commands,
    manifest_locations,
    manifest_naming,
    manifest_section,
)


def tests_context(
    phase: Phase,
    task: dict[str, Any],
    manifest_path: Path,
    manifest: dict[str, Any] | None = None,
) -> str:
    required, specified = _tests_required(task)
    if not specified:
        return "Test requirements:\n- tests_required not specified for this task."

    phase_required = _tests_for_phase(phase, required)
    if not phase_required:
        return "Test requirements:\n- No tests required for this phase."

    manifest = manifest or load_tests_manifest(manifest_path)
    if not manifest:
        return (
            "Test requirements:\n"
            f"- Required for this phase: {', '.join(phase_required)}\n"
            f"- Tests manifest not found at: {manifest_path}"
        )

    lines = ["Test requirements:"]
    lines.append(f"- Required for this phase: {', '.join(phase_required)}")
    lines.append(f"- Manifest path: {manifest_path}")

    for test_type in phase_required:
        section = manifest_section(manifest, test_type)
        if not section:
            lines.append(f"- {test_type}: not defined in manifest")
            continue
        commands = manifest_commands(section)
        locations = manifest_locations(section)
        naming = manifest_naming(section)
        lines.append(f"- {test_type}:")
        if commands:
            lines.append("  commands:")
            lines.extend([f"    - {cmd}" for cmd in commands])
        if locations:
            lines.append("  locations:")
            lines.extend([f"    - {loc}" for loc in locations])
        if naming:
            lines.append("  naming:")
            lines.extend([f"    - {rule}" for rule in naming])
    return "\n".join(lines)


def docs_policy_context(policy_path: Path) -> str | None:
    if not policy_path.exists():
        return None
    try:
        content = policy_path.read_text(encoding="utf-8").strip()
    except Exception:
        return f"Documentation policy:\n- (failed to read {policy_path})"
    if not content:
        return f"Documentation policy:\n- (empty file at {policy_path})"
    return f"Documentation policy ({policy_path}):\n{content}"


def architecture_context(project_root: Path, artifacts_dir: Path | None = None) -> str | None:
    # 1. Try ARCHITECTURE.md in project root
    path = project_root / "ARCHITECTURE.md"
    if path.exists():
        try:
            content = path.read_text(encoding="utf-8").strip()
            if content:
                return f"Architecture overview ({path}):\n{content}"
        except Exception:
            return f"Architecture overview:\n- (failed to read {path})"

    # 2. Try DESIGN_ARCHITECT.yaml in artifacts dir
    if artifacts_dir:
        # Search for any task directory containing DESIGN_ARCHITECT.yaml, or a global one?
        # The prompt_builder passes 'artifacts_dir' which is the base artifacts dir.
        # DESIGN_ARCHITECT.yaml is typically in a task folder, BUT in this flow,
        # it seems to be treated as a project-level artifact in some contexts.
        # However, checking 'artifacts_dir' listing is safer.
        # Actually, standard practice in this codebase seems to be artifacts_dir / "DESIGN_ARCHITECT.yaml" 
        # or inside a task folder.
        # Let's assume it might be in a task folder. Finding the latest valid one is complex.
        # But wait, 'architect.md' says: "Output: DESIGN_ARCHITECT.yaml (write to $PROJECT_ROOT/.orchestra/artifacts)"
        # So it is at the root of artifacts_dir or in a specific task dir. 
        # Given the instruction "$PROJECT_ROOT/.orchestra/artifacts", let's check there.
        
        design_path = artifacts_dir / "DESIGN_ARCHITECT.yaml"
        if design_path.exists():
            try:
                content = design_path.read_text(encoding="utf-8")
                data = yaml.safe_load(content)
                if isinstance(data, dict):
                    arch = data.get("architecture")
                    if arch:
                        # Extract relevant parts
                        overview = arch.get("overview")
                        structure = arch.get("repository_structure")
                        components = arch.get("components")
                        
                        parts = []
                        if overview:
                            parts.append(f"Overview: {overview}")
                        if structure:
                            parts.append("Repository Structure:")
                            if isinstance(structure, list):
                                for item in structure:
                                    if isinstance(item, dict):
                                        p = item.get("path", "")
                                        d = item.get("description", "")
                                        parts.append(f"- {p}: {d}")
                                    else:
                                        parts.append(f"- {item}")
                            else:
                                parts.append(str(structure))
                        if components:
                            parts.append("Components:")
                            for c in components:
                                if isinstance(c, dict):
                                    name = c.get("name", "unknown")
                                    resp = c.get("responsibility", "")
                                    parts.append(f"- {name}: {resp}")
                        
                        if parts:
                            return f"Architecture overview (from {design_path}):\n" + "\n".join(parts)
            except Exception:
                pass
    
    return None


def review_context(workspace_dir: Path) -> str:
    repo_root = _git_repo_root(workspace_dir)
    if not repo_root:
        return "Review context:\n- Git repository not found; diff unavailable."

    changed = _git_status(repo_root)
    diff_text = _git_diff(repo_root)

    lines = ["Review context:", "Changed files (git status):"]
    if changed:
        lines.extend([f"- {line}" for line in _truncate_list(changed, 50)])
    else:
        lines.append("- (no tracked changes detected)")

    if diff_text:
        truncated = _truncate_diff(diff_text, max_lines=200, max_chars=8000)
        lines.extend(
            [
                "",
                "Short unified diff (truncated):",
                "```diff",
                truncated,
                "```",
            ]
        )
    else:
        lines.extend(["", "Short unified diff:", "(no diff content detected)"])
    return "\n".join(lines)


def _tests_required(task: dict[str, Any]) -> tuple[list[str], bool]:
    if "tests_required" in task:
        return _normalize_tests(task.get("tests_required")), True
    payload = task.get("payload", {})
    if isinstance(payload, dict) and "tests_required" in payload:
        return _normalize_tests(payload.get("tests_required")), True
    return [], False


def _normalize_tests(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value if item]
    return []


def _tests_for_phase(phase: Phase, required: list[str]) -> list[str]:
    mapping = {
        Phase.IMPLEMENT: {"unit"},
        Phase.REVIEW: set(),
        Phase.PATCH: set(),
        Phase.QA: {"integration", "e2e"},
        Phase.DOCS: set(),
        Phase.INTEGRATE: set(),
    }
    allowed = mapping.get(phase, set())
    return [t for t in required if t in allowed]


def _git_repo_root(start_dir: Path) -> Path | None:
    code, stdout, _stderr = _run_git(["git", "-C", str(start_dir), "rev-parse", "--show-toplevel"])
    if code != 0 or not stdout.strip():
        return None
    return Path(stdout.strip())


def _git_status(repo_root: Path) -> list[str]:
    code, stdout, _stderr = _run_git(["git", "status", "--porcelain=v1"], cwd=repo_root)
    if code != 0:
        return []
    return [line.rstrip() for line in stdout.splitlines() if line.strip()]


def _git_diff(repo_root: Path) -> str:
    code, stdout, _stderr = _run_git(["git", "diff", "-U3", "HEAD"], cwd=repo_root)
    if code == 0:
        return stdout
    code, stdout, _stderr = _run_git(["git", "diff", "-U3", "--"], cwd=repo_root)
    if code == 0:
        return stdout
    return ""


def _truncate_list(items: list[str], max_items: int) -> list[str]:
    if len(items) <= max_items:
        return items
    remaining = len(items) - max_items
    return items[:max_items] + [f"... ({remaining} more)"]


def _truncate_diff(text: str, max_lines: int, max_chars: int) -> str:
    lines = text.splitlines()
    if len(lines) > max_lines:
        lines = lines[:max_lines] + ["... (diff truncated)"]
    result = "\n".join(lines)
    if len(result) > max_chars:
        result = result[:max_chars] + "\n... (diff truncated)"
    return result


def _run_git(args: list[str], cwd: Path | None = None) -> tuple[int, str, str]:
    try:
        result = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
        )
        return result.returncode, result.stdout, result.stderr
    except FileNotFoundError:
        return 127, "", "git not found"
