from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OrchestratorConfig:
    root_dir: Path
    project_root: Path
    workspace_dir: Path
    tests_dir: Path
    docs_dir: Path
    plan_path: Path
    opencode_base_url: str
    opencode_directory: Path
    opencode_model_provider: str
    opencode_model_id: str
    opencode_timeout: int
    opencode_wait_seconds: int
    max_concurrency: int
    max_phase_attempts: int
    state_db: Path
    log_dir: Path
    artifacts_dir: Path
    tests_manifest_path: Path
    docs_policy_path: Path
    plan_repair_max_attempts: int


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _resolve_path(path: Path, base: Path) -> Path:
    return path if path.is_absolute() else (base / path)


def load_config(env: dict[str, str] | None = None) -> OrchestratorConfig:
    env = env or os.environ
    root_dir = Path(env.get("ORCHESTRA_ROOT", str(_repo_root()))).expanduser()
    project_root = Path(env.get("PROJECT_ROOT", str(root_dir))).expanduser()
    project_root = _resolve_path(project_root, root_dir)
    workspace_dir = Path(env.get("WORKSPACE_DIR", str(project_root / "src"))).expanduser()
    workspace_dir = _resolve_path(workspace_dir, project_root)
    tests_dir = Path(env.get("TESTS_DIR", str(project_root / "test"))).expanduser()
    tests_dir = _resolve_path(tests_dir, project_root)
    docs_dir = Path(env.get("DOCS_DIR", str(project_root / "docs"))).expanduser()
    docs_dir = _resolve_path(docs_dir, project_root)
    artifacts_dir = Path(env.get("ARTIFACTS_DIR", str(project_root / "artifacts"))).expanduser()
    artifacts_dir = _resolve_path(artifacts_dir, project_root)
    plan_path = Path(env.get("PLAN_PATH", str(artifacts_dir / "PLAN_STRATEGIST.yaml"))).expanduser()
    plan_path = _resolve_path(plan_path, project_root)
    opencode_base_url = env.get("OPENCODE_BASE_URL", "http://127.0.0.1:4096").rstrip("/")
    opencode_directory = Path(env.get("OPENCODE_DIRECTORY", str(workspace_dir))).expanduser()
    opencode_directory = _resolve_path(opencode_directory, project_root)
    opencode_model_provider = env.get("OPENCODE_MODEL_PROVIDER", "")
    opencode_model_id = env.get("OPENCODE_MODEL_ID", "")
    opencode_timeout = int(env.get("OPENCODE_TIMEOUT", env.get("WRAPPER_TIMEOUT", "600")))
    opencode_wait_seconds = int(env.get("OPENCODE_WAIT_SECONDS", "120"))
    max_concurrency = int(env.get("MAX_CONCURRENCY", "2"))
    max_phase_attempts = int(env.get("MAX_PHASE_ATTEMPTS", "3"))
    state_db = Path(env.get("STATE_DB", str(project_root / ".orchestra" / "state.db"))).expanduser()
    state_db = _resolve_path(state_db, project_root)
    log_dir = Path(env.get("LOG_DIR", str(project_root / ".orchestra" / "logs"))).expanduser()
    log_dir = _resolve_path(log_dir, project_root)
    tests_manifest_path = Path(
        env.get("TESTS_MANIFEST_PATH", str(artifacts_dir / "tests.yaml"))
    ).expanduser()
    tests_manifest_path = _resolve_path(tests_manifest_path, project_root)
    docs_policy_path = Path(
        env.get("DOCS_POLICY_PATH", str(artifacts_dir / "DOCS_POLICY_ARCHITECT.yaml"))
    ).expanduser()
    docs_policy_path = _resolve_path(docs_policy_path, project_root)
    plan_repair_max_attempts = int(env.get("PLAN_REPAIR_MAX_ATTEMPTS", "2"))
    return OrchestratorConfig(
        root_dir=root_dir,
        project_root=project_root,
        workspace_dir=workspace_dir,
        tests_dir=tests_dir,
        docs_dir=docs_dir,
        plan_path=plan_path,
        opencode_base_url=opencode_base_url,
        opencode_directory=opencode_directory,
        opencode_model_provider=opencode_model_provider,
        opencode_model_id=opencode_model_id,
        opencode_timeout=opencode_timeout,
        opencode_wait_seconds=opencode_wait_seconds,
        max_concurrency=max_concurrency,
        max_phase_attempts=max_phase_attempts,
        state_db=state_db,
        log_dir=log_dir,
        artifacts_dir=artifacts_dir,
        tests_manifest_path=tests_manifest_path,
        docs_policy_path=docs_policy_path,
        plan_repair_max_attempts=plan_repair_max_attempts,
    )
