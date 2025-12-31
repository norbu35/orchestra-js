from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class ArtifactSpec:
    phase: str
    filename: str
    expected_id: str
    allowed_statuses: set[str]
    ok_statuses: set[str]
    status_path: list[str]
    required_fields: list[list[str]] = field(default_factory=list)


@dataclass(frozen=True)
class ArtifactResult:
    path: Path
    exists: bool
    valid: bool
    ok: bool
    status: str | None
    payload: dict[str, Any] | None

    def is_ok(self) -> bool:
        return self.valid and self.ok


def artifact_path(base_dir: Path, task_id: str, filename: str) -> Path:
    return base_dir / task_id / filename


def read_artifact(path: Path, spec: ArtifactSpec) -> ArtifactResult:
    if not path.exists():
        return ArtifactResult(path=path, exists=False, valid=False, ok=False, status=None, payload=None)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:
        return ArtifactResult(path=path, exists=True, valid=False, ok=False, status=None, payload=None)
    if not isinstance(data, dict):
        return ArtifactResult(path=path, exists=True, valid=False, ok=False, status=None, payload=None)
    artifact = data.get("artifact")
    if not isinstance(artifact, dict):
        return ArtifactResult(path=path, exists=True, valid=False, ok=False, status=None, payload=data)
    if artifact.get("id") != spec.expected_id:
        return ArtifactResult(path=path, exists=True, valid=False, ok=False, status=None, payload=data)
    status = _read_path(data, spec.status_path)
    if not isinstance(status, str):
        return ArtifactResult(path=path, exists=True, valid=False, ok=False, status=None, payload=data)
    if status not in spec.allowed_statuses:
        return ArtifactResult(path=path, exists=True, valid=False, ok=False, status=status, payload=data)
    for required_path in spec.required_fields:
        value = _read_path(data, required_path)
        if value is None:
            return ArtifactResult(path=path, exists=True, valid=False, ok=False, status=status, payload=data)
        if isinstance(value, str) and not value.strip():
            return ArtifactResult(path=path, exists=True, valid=False, ok=False, status=status, payload=data)
        if isinstance(value, list) and not value:
            return ArtifactResult(path=path, exists=True, valid=False, ok=False, status=status, payload=data)
        if isinstance(value, dict) and not value:
            return ArtifactResult(path=path, exists=True, valid=False, ok=False, status=status, payload=data)
    ok = status in spec.ok_statuses
    return ArtifactResult(path=path, exists=True, valid=True, ok=ok, status=status, payload=data)


def _read_path(data: dict[str, Any], path: list[str]) -> Any:
    current: Any = data
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current
