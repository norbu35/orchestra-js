from __future__ import annotations

from pathlib import Path
from typing import Any

from engine.context_builders import docs_policy_context, review_context, tests_context
from engine.prompts import build_prompt
from engine.state_machine import Phase


class PromptBuilder:
    def __init__(
        self,
        artifacts_dir: Path,
        project_root: Path,
        workspace_dir: Path,
        tests_dir: Path,
        docs_dir: Path,
        tests_manifest_path: Path,
        docs_policy_path: Path,
    ) -> None:
        self.artifacts_dir = artifacts_dir
        self.project_root = project_root
        self.workspace_dir = workspace_dir
        self.tests_dir = tests_dir
        self.docs_dir = docs_dir
        self.tests_manifest_path = tests_manifest_path
        self.docs_policy_path = docs_policy_path

    def set_tests_manifest_path(self, path: Path) -> None:
        self.tests_manifest_path = path

    def build(
        self,
        phase: Phase,
        task: dict[str, Any],
        tests_manifest: dict[str, Any] | None = None,
        workspace_dir: Path | None = None,
        tests_dir: Path | None = None,
        docs_dir: Path | None = None,
    ) -> str:
        workspace_dir = workspace_dir or self.workspace_dir
        tests_dir = tests_dir or self.tests_dir
        docs_dir = docs_dir or self.docs_dir
        extra_parts: list[str] = []
        tests_context_text = tests_context(
            phase,
            task,
            self.tests_manifest_path,
            tests_manifest,
        )
        if tests_context_text:
            extra_parts.append(tests_context_text)
        docs_policy_text = docs_policy_context(self.docs_policy_path)
        if docs_policy_text:
            extra_parts.append(docs_policy_text)
        elif phase == Phase.DOCS:
            extra_parts.append(
                f"Documentation policy:\n- (missing) expected at {self.docs_policy_path}"
            )
        if phase == Phase.REVIEW:
            extra_parts.append(review_context(workspace_dir))
        if phase in {Phase.IMPLEMENT, Phase.PATCH}:
            extra_parts.append(
                "\n".join([
                    "OpenAPI update policy:",
                    "- Do not edit openapi.yaml or openapi.yml directly.",
                    "- Add path fragments under openapi/paths/<path>.yaml (example: openapi/paths/users/{id}.yaml for /users/{id}).",
                    "- Each fragment file should map HTTP methods to operations (get/post/etc).",
                    "- Ensure openapi/base.yaml exists with openapi/info/paths; create it if missing.",
                ])
            )
        if phase == Phase.DOCS:
            task_id = str(task.get("id") or "TASK")
            changes_path = (docs_dir / "changes" / f"{task_id}.md").as_posix()
            extra_parts.append(
                "\n".join([
                    "Documentation output instructions:",
                    f"- Write documentation updates to {changes_path}.",
                    "- Do not edit README.md directly; README is assembled automatically.",
                    "- If targeting a shared doc, add a section heading with the target file path:",
                    "  - # README.md",
                    "  - # CHANGELOG.md",
                    "  - # docs/index.md",
                    "- Content without a target heading defaults to README updates.",
                    "- Keep entries concise and task-scoped.",
                ])
            )
        extra_context = "\n\n".join(extra_parts) if extra_parts else None
        return build_prompt(
            phase,
            task,
            self.artifacts_dir,
            self.project_root,
            workspace_dir,
            tests_dir,
            docs_dir,
            extra_context=extra_context,
        )
