from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OrchestratorConfig:
    root_dir: Path
    workspace_dir: Path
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
    plan_repair_max_attempts: int


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def load_config(env: dict[str, str] | None = None) -> OrchestratorConfig:
    env = env or os.environ
    root_dir = Path(env.get("ORCHESTRA_ROOT", str(_repo_root()))).expanduser()
    workspace_dir = Path(env.get("WORKSPACE_DIR", str(root_dir))).expanduser()
    plan_path = Path(env.get("PLAN_PATH", str(root_dir / "PLAN_STRATEGIST.yaml"))).expanduser()
    opencode_base_url = env.get("OPENCODE_BASE_URL", "http://127.0.0.1:4096").rstrip("/")
    opencode_directory = Path(env.get("OPENCODE_DIRECTORY", str(workspace_dir))).expanduser()
    opencode_model_provider = env.get("OPENCODE_MODEL_PROVIDER", "")
    opencode_model_id = env.get("OPENCODE_MODEL_ID", "")
    opencode_timeout = int(env.get("OPENCODE_TIMEOUT", env.get("WRAPPER_TIMEOUT", "600")))
    opencode_wait_seconds = int(env.get("OPENCODE_WAIT_SECONDS", "120"))
    max_concurrency = int(env.get("MAX_CONCURRENCY", "2"))
    max_phase_attempts = int(env.get("MAX_PHASE_ATTEMPTS", "3"))
    state_db = Path(env.get("STATE_DB", str(root_dir / "orchestrator" / "state.db"))).expanduser()
    log_dir = Path(env.get("LOG_DIR", str(root_dir / "logs"))).expanduser()
    artifacts_dir = Path(env.get("ARTIFACTS_DIR", str(workspace_dir / "artifacts"))).expanduser()
    tests_manifest_path = Path(
        env.get("TESTS_MANIFEST_PATH", str(artifacts_dir.parent / "tests.yaml"))
    ).expanduser()
    plan_repair_max_attempts = int(env.get("PLAN_REPAIR_MAX_ATTEMPTS", "2"))
    return OrchestratorConfig(
        root_dir=root_dir,
        workspace_dir=workspace_dir,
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
        plan_repair_max_attempts=plan_repair_max_attempts,
    )
