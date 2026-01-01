from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None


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
    opencode_model_pool: tuple["ModelSpec", ...]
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
    worktree_strategy: str
    worktree_root: Path
    worktree_base_branch: str
    worktree_auto_merge: bool


@dataclass(frozen=True)
class ModelSpec:
    provider_id: str
    model_id: str


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _resolve_path(path: Path, base: Path) -> Path:
    return path if path.is_absolute() else (base / path)


def _load_project_config(project_root: Path) -> dict[str, Any]:
    config_path = project_root / ".orchestra" / "config"
    legacy_env_path = project_root / ".env"

    if config_path.exists():
        try:
            with open(config_path, "rb") as f:
                return tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise ValueError(f"Invalid TOML config at {config_path}: {e}")

    if legacy_env_path.exists():
        env_config: dict[str, Any] = {}
        with open(legacy_env_path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    env_config[key] = value
        return env_config

    return {}


def _merge_config(env: dict[str, str], project_config: dict[str, Any]) -> dict[str, str]:
    merged = dict(env)

    for key, value in project_config.items():
        if isinstance(value, bool):
            merged[key] = "true" if value else "false"
        elif isinstance(value, int):
            merged[key] = str(value)
        elif isinstance(value, str):
            merged[key] = value
        else:
            merged[key] = str(value)

    return merged


def load_config(env: dict[str, str] | None = None) -> OrchestratorConfig:
    env = env or os.environ
    root_dir = Path(env.get("ORCHESTRA_ROOT", str(_repo_root()))).expanduser()

    project_root_env = env.get("PROJECT_ROOT", "")
    if not project_root_env:
        project_root = root_dir
    else:
        project_root = Path(project_root_env).expanduser()
        project_root = _resolve_path(project_root, root_dir)

    project_config = _load_project_config(project_root)
    effective_env = _merge_config(env, project_config)

    workspace_dir = Path(effective_env.get("WORKSPACE_DIR", str(project_root / "src"))).expanduser()
    workspace_dir = _resolve_path(workspace_dir, project_root)
    tests_dir = Path(effective_env.get("TESTS_DIR", str(project_root / "test"))).expanduser()
    tests_dir = _resolve_path(tests_dir, project_root)
    docs_dir = Path(effective_env.get("DOCS_DIR", str(project_root / "docs"))).expanduser()
    docs_dir = _resolve_path(docs_dir, project_root)
    artifacts_dir = Path(
        effective_env.get("ARTIFACTS_DIR", str(project_root / ".orchestra" / "artifacts"))
    ).expanduser()
    artifacts_dir = _resolve_path(artifacts_dir, project_root)
    plan_path = Path(effective_env.get("PLAN_PATH", str(artifacts_dir / "PLAN_STRATEGIST.yaml"))).expanduser()
    plan_path = _resolve_path(plan_path, project_root)
    opencode_base_url = effective_env.get("OPENCODE_BASE_URL", "http://127.0.0.1:4096").rstrip("/")
    opencode_directory = Path(effective_env.get("OPENCODE_DIRECTORY", str(workspace_dir))).expanduser()
    opencode_directory = _resolve_path(opencode_directory, project_root)
    opencode_model_provider = effective_env.get("OPENCODE_MODEL_PROVIDER", "")
    opencode_model_id = effective_env.get("OPENCODE_MODEL_ID", "")
    model_pool = _parse_model_pool(effective_env.get("OPENCODE_MODEL_POOL", ""))
    if model_pool:
        opencode_model_provider = model_pool[0].provider_id
        opencode_model_id = model_pool[0].model_id
    elif opencode_model_provider and opencode_model_id:
        model_pool = [ModelSpec(opencode_model_provider, opencode_model_id)]
    opencode_timeout = int(effective_env.get("OPENCODE_TIMEOUT", effective_env.get("WRAPPER_TIMEOUT", "600")))
    opencode_wait_seconds = int(effective_env.get("OPENCODE_WAIT_SECONDS", "120"))
    max_concurrency = int(effective_env.get("MAX_CONCURRENCY", "2"))
    max_phase_attempts = int(effective_env.get("MAX_PHASE_ATTEMPTS", "3"))
    state_db = Path(effective_env.get("STATE_DB", str(project_root / ".orchestra" / "state.db"))).expanduser()
    state_db = _resolve_path(state_db, project_root)
    log_dir = Path(effective_env.get("LOG_DIR", str(project_root / ".orchestra" / "logs"))).expanduser()
    log_dir = _resolve_path(log_dir, project_root)
    tests_manifest_path = Path(
        effective_env.get("TESTS_MANIFEST_PATH", str(artifacts_dir / "tests.yaml"))
    ).expanduser()
    tests_manifest_path = _resolve_path(tests_manifest_path, project_root)
    docs_policy_path = Path(
        effective_env.get("DOCS_POLICY_PATH", str(artifacts_dir / "DOCS_POLICY_ARCHITECT.yaml"))
    ).expanduser()
    docs_policy_path = _resolve_path(docs_policy_path, project_root)
    plan_repair_max_attempts = int(effective_env.get("PLAN_REPAIR_MAX_ATTEMPTS", "2"))
    worktree_strategy = effective_env.get("WORKTREE_STRATEGY", "per_task").strip().lower()
    worktree_root = Path(
        effective_env.get("WORKTREE_ROOT", str(project_root / ".orchestra" / "worktrees"))
    ).expanduser()
    worktree_root = _resolve_path(worktree_root, project_root)
    worktree_base_branch = effective_env.get("WORKTREE_BASE_BRANCH", "main")
    worktree_auto_merge = effective_env.get("WORKTREE_AUTO_MERGE", "true").strip().lower() in (
        "1",
        "true",
        "yes",
        "y",
        "on",
    )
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
        opencode_model_pool=tuple(model_pool),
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
        worktree_strategy=worktree_strategy,
        worktree_root=worktree_root,
        worktree_base_branch=worktree_base_branch,
        worktree_auto_merge=worktree_auto_merge,
    )


def _parse_model_pool(raw: str) -> list[ModelSpec]:
    if not raw:
        return []
    items = [item.strip() for item in raw.split(",") if item.strip()]
    pool: list[ModelSpec] = []
    for item in items:
        provider_id = ""
        model_id = ""
        if "/" in item:
            provider_id, model_id = item.split("/", 1)
        if provider_id.strip() and model_id.strip():
            pool.append(ModelSpec(provider_id.strip(), model_id.strip()))
    return pool
