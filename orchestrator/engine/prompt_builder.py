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
