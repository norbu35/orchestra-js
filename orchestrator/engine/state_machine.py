from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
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
    INTEGRATE = "integrate"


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
    integrate: ArtifactResult | None


INTEGRATION_REQUEST_FILE = "INTEGRATION_REQUEST.yaml"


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
                filename="QA_SABOTEUR.yaml",
                expected_id="QA_SABOTEUR",
                allowed_statuses={"pass", "fail"},
                ok_statuses={"pass"},
                status_path=["artifact", "status"],
                required_fields=[
                    ["tests", "run"],
                    ["results", "acceptance_criteria"],
                ],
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
            Phase.INTEGRATE: ArtifactSpec(
                phase=Phase.INTEGRATE.value,
                filename="INTEGRATION_MEDIATOR.yaml",
                expected_id="INTEGRATION_MEDIATOR",
                allowed_statuses={"resolved", "skipped", "blocked"},
                ok_statuses={"resolved", "skipped"},
                status_path=["artifact", "status"],
                required_fields=[["summary", "outcome"]],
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
            integrate=results.get(Phase.INTEGRATE),
        )

    def decide_next(self, task_id: str) -> PhaseDecision:
        artifacts = self.load_artifacts(task_id)

        integration_needed = _integration_needs_run(self.artifacts_dir, task_id, artifacts.integrate)
        if integration_needed:
            return PhaseDecision(phase=Phase.INTEGRATE, blocked=False)
        if artifacts.integrate and artifacts.integrate.valid and artifacts.integrate.status == "blocked":
            return PhaseDecision(phase=None, blocked=True, reason="integrate blocked")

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
                # After a patch, re-review if the patch is newer than the review.
                if _artifact_is_newer(patch, review):
                    return PhaseDecision(phase=Phase.REVIEW, blocked=False)
                return PhaseDecision(phase=Phase.PATCH, blocked=False)
            if patch and patch.valid and patch.status == "blocked":
                return PhaseDecision(phase=None, blocked=True, reason="patch blocked")
            return PhaseDecision(phase=Phase.PATCH, blocked=False)

        if review.status == "approved":
            if qa and qa.valid:
                if qa.status == "fail":
                    if _qa_requires_patch(qa):
                        return PhaseDecision(phase=Phase.PATCH, blocked=False)
                    return PhaseDecision(
                        phase=None,
                        blocked=True,
                        reason="qa failed (no actionable fixes provided)",
                    )
                if qa.status == "pass":
                    if _requires_rereview(review, patch, qa):
                        return PhaseDecision(phase=Phase.REVIEW, blocked=False)
                    return docs_decision()
            return PhaseDecision(phase=Phase.QA, blocked=False)

        return PhaseDecision(phase=None, blocked=True, reason="invalid review status")


def _requires_rereview(
    review: ArtifactResult | None,
    patch: ArtifactResult | None,
    qa: ArtifactResult | None,
) -> bool:
    patch_flag = _read_bool(patch, ["summary", "requires_rereview"])
    qa_flag = _read_bool(qa, ["handoff", "to_inquisitor", "rereview_recommended"])

    if patch_flag:
        if review is None or not review.exists:
            return True
        if _artifact_is_newer(patch, review):
            return True
    if qa_flag:
        if review is None or not review.exists:
            return True
        if _artifact_is_newer(qa, review):
            return True
    return False


def _qa_requires_patch(qa: ArtifactResult | None) -> bool:
    required = _read_list(qa, ["handoff", "to_surgeon", "required_fixes"])
    if required is None:
        return False
    return any(str(item).strip() for item in required)


def _artifact_is_newer(candidate: ArtifactResult | None, reference: ArtifactResult | None) -> bool:
    candidate_ts = _artifact_timestamp(candidate)
    reference_ts = _artifact_timestamp(reference)
    if candidate_ts is None or reference_ts is None:
        return False
    return candidate_ts > reference_ts


def _artifact_timestamp(result: ArtifactResult | None) -> float | None:
    if not result or not result.exists:
        return None
    parsed_ts: float | None = None
    payload = result.payload or {}
    if isinstance(payload, dict):
        artifact = payload.get("artifact")
        if isinstance(artifact, dict):
            ts = artifact.get("last_updated_utc")
            if isinstance(ts, str):
                parsed = _parse_iso(ts)
                if parsed is not None:
                    parsed_ts = parsed.timestamp()
    try:
        file_ts = result.path.stat().st_mtime
    except Exception:
        file_ts = None
    if file_ts is None:
        return parsed_ts
    if parsed_ts is None:
        return file_ts
    # Prefer file mtime when the artifact's timestamp looks skewed.
    if abs(parsed_ts - file_ts) > 300:
        return file_ts
    return parsed_ts


def _integration_request_path(artifacts_dir: Path, task_id: str) -> Path:
    return artifacts_dir / task_id / INTEGRATION_REQUEST_FILE


def _integration_request_timestamp(artifacts_dir: Path, task_id: str) -> float | None:
    path = _integration_request_path(artifacts_dir, task_id)
    if not path.exists():
        return None
    try:
        return path.stat().st_mtime
    except Exception:
        return None


def _integration_needs_run(
    artifacts_dir: Path,
    task_id: str,
    integrate: ArtifactResult | None,
) -> bool:
    request_ts = _integration_request_timestamp(artifacts_dir, task_id)
    if request_ts is None:
        return False
    integrator_ts = _artifact_timestamp(integrate)
    if integrator_ts is None:
        return True
    return request_ts > integrator_ts


def _parse_iso(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _read_bool(result: ArtifactResult | None, path: list[str]) -> bool:
    if not result or not result.payload:
        return False
    current: Any = result.payload
    for key in path:
        if not isinstance(current, dict):
            return False
        current = current.get(key)
    return bool(current)


def _read_list(result: ArtifactResult | None, path: list[str]) -> list[Any] | None:
    if not result or not result.payload:
        return None
    current: Any = result.payload
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    if isinstance(current, list):
        return current
    return None
