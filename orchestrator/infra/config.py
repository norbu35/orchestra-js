from __future__ import annotations

import os
import sys
import warnings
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
    plan_repair_model: str
    worktree_strategy: str
    worktree_root: Path
    worktree_base_branch: str
    worktree_auto_merge: bool
    mediator_model_provider: str
    mediator_model_id: str


@dataclass(frozen=True)
class ModelSpec:
    provider_id: str
    model_id: str


def _repo_root() -> Path:
    """Return the Orchestra repo root (not the orchestrator package root).

    This repo is a monorepo containing `orchestrator/` and `web/`. When running
    the API directly (e.g. `uvicorn api.app:app`) without environment variables,
    defaulting to the package root causes paths like `.orchestra/...` to resolve
    under `orchestrator/`, which is surprising and breaks plan loading.

    If this code is vendored into a standalone orchestrator-only repo (no `web/`),
    fall back to the package root.
    """
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "orchestrator").is_dir() and (candidate / "web").is_dir():
            return candidate
    return here.parents[1]


def _detect_project_root(start: Path) -> Path | None:
    """Walk up from `start` to find an Orchestra project root."""
    current = start.resolve()
    while True:
        if (current / ".orchestra" / "config").exists() or (current / ".env").exists():
            return current
        if current.parent == current:
            return None
        current = current.parent


def _resolve_path(path: Path, base: Path, expand_user: bool = True) -> Path:
    if expand_user:
        path = path.expanduser()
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


def _validate_project_config(project_root: Path, config: dict[str, Any]) -> list[str]:
    warnings: list[str] = []

    expected_defaults = {
        "workspace_dir": str(project_root),
        "tests_dir": str(project_root / "test"),
        "docs_dir": str(project_root / "docs"),
        "artifacts_dir": str(project_root / ".orchestra" / "artifacts"),
        "state_db": str(project_root / ".orchestra" / "state.db"),
        "log_dir": str(project_root / ".orchestra" / "logs"),
    }

    # Check directory configuration
    directories = config.get("directories", {})
    if isinstance(directories, dict):
        for key, expected_path in expected_defaults.items():
            actual_path = directories.get(key)
            if actual_path and actual_path != expected_path:
                warnings.append(
                    f"Custom {key} in project config: {actual_path} (default would be {expected_path})"
                )

    return warnings


def _merge_config(env: dict[str, str], project_config: dict[str, Any]) -> dict[str, str]:
    merged = dict(env)

    for key, value in project_config.items():
        if isinstance(value, bool):
            merged[key] = "true" if value else "false"
        elif isinstance(value, int):
            merged[key] = str(value)
        elif isinstance(value, str):
            merged[key] = value
        elif isinstance(value, dict):
            for nested_key, nested_value in value.items():
                env_key = _config_env_key(str(key), str(nested_key))
                if isinstance(nested_value, bool):
                    merged[env_key] = "true" if nested_value else "false"
                elif isinstance(nested_value, int):
                    merged[env_key] = str(nested_value)
                elif isinstance(nested_value, str):
                    merged[env_key] = nested_value
                else:
                    merged[env_key] = str(nested_value)
        else:
            merged[key] = str(value)

    return merged


def _config_env_key(section: str, key: str) -> str:
    section_key = section.strip().lower()
    nested_key = key.strip().lower()

    if section_key == "opencode":
        if nested_key == "plan_repair_model":
            return "PLAN_REPAIR_MODEL"
        return f"OPENCODE_{key}".upper().replace("-", "_")

    if section_key == "worktree":
        return f"WORKTREE_{key}".upper().replace("-", "_")

    if section_key == "directories":
        if nested_key == "worktrees_dir":
            return "WORKTREE_ROOT"
        return key.upper().replace("-", "_")

    # limits and any unknown sections default to unprefixed env vars
    return key.upper().replace("-", "_")


def load_config(env: dict[str, str] | None = None) -> OrchestratorConfig:
    env_dict = env or dict(os.environ)
    root_dir = Path(env_dict.get("ORCHESTRA_ROOT", str(_repo_root()))).expanduser()

    project_root_env = env_dict.get("PROJECT_ROOT", "")
    if not project_root_env:
        detected = _detect_project_root(Path.cwd())
        if detected is None:
            detected = _detect_project_root(root_dir)
        project_root = detected or root_dir
    else:
        project_root = Path(project_root_env).expanduser()
        project_root = _resolve_path(project_root, root_dir)

    project_config = _load_project_config(project_root)

    # Validate project config and issue warnings for non-standard paths
    config_warnings = _validate_project_config(project_root, project_config)
    for warning in config_warnings:
        warnings.warn(f"[config] {warning}")

    effective_env = _merge_config(env_dict, project_config)

    workspace_dir = Path(effective_env.get("WORKSPACE_DIR", str(project_root))).expanduser()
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
    plan_repair_model = effective_env.get("PLAN_REPAIR_MODEL", "")
    mediator_model_provider = effective_env.get("MEDIATOR_MODEL_PROVIDER", "openai")
    mediator_model_id = effective_env.get("MEDIATOR_MODEL_ID", "gpt-5.2-pro")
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
        plan_repair_model=plan_repair_model,
        worktree_strategy=worktree_strategy,
    worktree_root=worktree_root,
    worktree_base_branch=worktree_base_branch,
    worktree_auto_merge=worktree_auto_merge,
    mediator_model_provider=mediator_model_provider,
    mediator_model_id=mediator_model_id,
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
