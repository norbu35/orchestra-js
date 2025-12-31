from __future__ import annotations

from pathlib import Path
from typing import Any

from engine.context_builders import review_context, tests_context
from engine.prompts import build_prompt
from engine.state_machine import Phase


class PromptBuilder:
    def __init__(self, artifacts_dir: Path, workspace_dir: Path, tests_manifest_path: Path) -> None:
        self.artifacts_dir = artifacts_dir
        self.workspace_dir = workspace_dir
        self.tests_manifest_path = tests_manifest_path

    def set_tests_manifest_path(self, path: Path) -> None:
        self.tests_manifest_path = path

    def build(
        self,
        phase: Phase,
        task: dict[str, Any],
        tests_manifest: dict[str, Any] | None = None,
    ) -> str:
        extra_parts: list[str] = []
        tests_context_text = tests_context(
            phase,
            task,
            self.tests_manifest_path,
            tests_manifest,
        )
        if tests_context_text:
            extra_parts.append(tests_context_text)
        if phase == Phase.REVIEW:
            extra_parts.append(review_context(self.workspace_dir))
        extra_context = "\n\n".join(extra_parts) if extra_parts else None
        return build_prompt(
            phase,
            task,
            self.artifacts_dir,
            self.workspace_dir,
            extra_context=extra_context,
        )
