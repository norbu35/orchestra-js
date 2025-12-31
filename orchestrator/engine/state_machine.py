from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from engine.artifacts import ArtifactSpec, ArtifactResult, artifact_path, read_artifact


class Phase(str, Enum):
    IMPLEMENT = "implement"
    REVIEW = "review"
    PATCH = "patch"
    QA = "qa"
    DOCS = "docs"


@dataclass(frozen=True)
class PhaseDecision:
    phase: Phase | None
    blocked: bool
    reason: str | None = None


@dataclass(frozen=True)
class PhaseArtifacts:
    implement: ArtifactResult | None
    review: ArtifactResult | None
    patch: ArtifactResult | None
    qa: ArtifactResult | None
    docs: ArtifactResult | None


class StateMachine:
    def __init__(self, artifacts_dir: Path) -> None:
        self.artifacts_dir = artifacts_dir
        self.specs = {
            Phase.IMPLEMENT: ArtifactSpec(
                phase=Phase.IMPLEMENT.value,
                filename="RESULT_ARTISAN.yaml",
                expected_id="RESULT_ARTISAN",
                allowed_statuses={"complete", "blocked"},
                ok_statuses={"complete"},
                status_path=["artifact", "status"],
            ),
            Phase.REVIEW: ArtifactSpec(
                phase=Phase.REVIEW.value,
                filename="REVIEW_INQUISITOR.yaml",
                expected_id="REVIEW_INQUISITOR",
                allowed_statuses={"approved", "needs_changes"},
                ok_statuses={"approved"},
                status_path=["artifact", "status"],
            ),
            Phase.PATCH: ArtifactSpec(
                phase=Phase.PATCH.value,
                filename="PATCH_SURGEON.yaml",
                expected_id="PATCH_SURGEON",
                allowed_statuses={"patched", "blocked"},
                ok_statuses={"patched"},
                status_path=["artifact", "status"],
            ),
            Phase.QA: ArtifactSpec(
                phase=Phase.QA.value,
                filename="QA_SABATEUR.yaml",
                expected_id="QA_SABATEUR",
                allowed_statuses={"pass", "fail"},
                ok_statuses={"pass"},
                status_path=["artifact", "status"],
            ),
            Phase.DOCS: ArtifactSpec(
                phase=Phase.DOCS.value,
                filename="DOCS_SCRIBE.yaml",
                expected_id="DOCS_SCRIBE",
                allowed_statuses={"updated", "skipped", "blocked"},
                ok_statuses={"updated", "skipped"},
                status_path=["artifact", "status"],
                required_fields=[["artifact", "summary"]],
            ),
        }

    def paths_for_task(self, task_id: str) -> dict[Phase, Path]:
        return {
            phase: artifact_path(self.artifacts_dir, task_id, spec.filename)
            for phase, spec in self.specs.items()
        }

    def load_artifacts(self, task_id: str) -> PhaseArtifacts:
        results: dict[Phase, ArtifactResult] = {}
        for phase, spec in self.specs.items():
            path = artifact_path(self.artifacts_dir, task_id, spec.filename)
            results[phase] = read_artifact(path, spec)
        return PhaseArtifacts(
            implement=results.get(Phase.IMPLEMENT),
            review=results.get(Phase.REVIEW),
            patch=results.get(Phase.PATCH),
            qa=results.get(Phase.QA),
            docs=results.get(Phase.DOCS),
        )

    def decide_next(self, task_id: str) -> PhaseDecision:
        artifacts = self.load_artifacts(task_id)
        implement = artifacts.implement
        if not implement or not implement.valid:
            return PhaseDecision(phase=Phase.IMPLEMENT, blocked=False)
        if implement.status == "blocked":
            return PhaseDecision(phase=None, blocked=True, reason="implement blocked")

        review = artifacts.review
        patch = artifacts.patch
        qa = artifacts.qa
        docs = artifacts.docs

        def docs_decision() -> PhaseDecision:
            if not docs or not docs.valid:
                return PhaseDecision(phase=Phase.DOCS, blocked=False)
            if docs.status == "blocked":
                return PhaseDecision(phase=None, blocked=True, reason="docs blocked")
            return PhaseDecision(phase=None, blocked=False)

        if not review or not review.valid:
            return PhaseDecision(phase=Phase.REVIEW, blocked=False)

        if review.status == "needs_changes":
            if patch and patch.valid and patch.status == "patched":
                if qa and qa.valid:
                    if qa.status == "fail":
                        return PhaseDecision(phase=Phase.PATCH, blocked=False)
                    if qa.status == "pass":
                        if _requires_rereview(patch, qa):
                            return PhaseDecision(phase=Phase.REVIEW, blocked=False)
                        return docs_decision()
                return PhaseDecision(phase=Phase.QA, blocked=False)
            if patch and patch.valid and patch.status == "blocked":
                return PhaseDecision(phase=None, blocked=True, reason="patch blocked")
            return PhaseDecision(phase=Phase.PATCH, blocked=False)

        if review.status == "approved":
            if qa and qa.valid:
                if qa.status == "fail":
                    return PhaseDecision(phase=Phase.PATCH, blocked=False)
                if qa.status == "pass":
                    if _requires_rereview(patch, qa):
                        return PhaseDecision(phase=Phase.REVIEW, blocked=False)
                    return docs_decision()
            return PhaseDecision(phase=Phase.QA, blocked=False)

        return PhaseDecision(phase=None, blocked=True, reason="invalid review status")


def _requires_rereview(patch: ArtifactResult | None, qa: ArtifactResult | None) -> bool:
    patch_flag = _read_bool(patch, ["summary", "requires_rereview"])
    qa_flag = _read_bool(qa, ["handoff", "to_inquisitor", "rereview_recommended"])
    return bool(patch_flag or qa_flag)


def _read_bool(result: ArtifactResult | None, path: list[str]) -> bool:
    if not result or not result.payload:
        return False
    current: Any = result.payload
    for key in path:
        if not isinstance(current, dict):
            return False
        current = current.get(key)
    return bool(current)
