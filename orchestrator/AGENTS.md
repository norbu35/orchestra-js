# Repository Guidelines

## Project Structure & Module Organization
This repository is the Python FastAPI orchestrator for the multi-agent pipeline.

- `api/app.py` exposes API endpoints and wires together the scheduler and storage.
- `engine/` contains orchestration logic:
  - `engine/scheduler.py`, `engine/state_machine.py`, and `engine/artifacts.py` implement phase transitions and artifact parsing.
  - `engine/prompt_builder.py`, `engine/prompts.py`, and `engine/context_builders.py` build prompts and context.
  - `engine/phase_runner.py` executes a single phase for a task.
- `infra/` contains infrastructure helpers:
- `infra/opencode_adapter.py` integrates with the OpenCode SDK.
  - `infra/store.py` persists task state in SQLite and writes logs.
  - `infra/config.py` centralizes environment-driven paths and settings.
- `planning/` contains plan parsing/validation/repair:
  - `planning/plan_io.py`, `planning/plan_validation.py`, `planning/plan_repair.py`
  - `planning/tests_manifest.py` for tests manifest resolution.
- `start.sh` / `stop.sh` manage local run lifecycle.
- Runtime data: `state.db` and `logs/` are created/updated locally.

## Build, Test, and Development Commands
- `PROJECT_ROOT=/path/to/project ./start.sh`  
  Creates `.venv`, installs `requirements.txt`, and starts Uvicorn on port 8000.
- `RELOAD=1 PROJECT_ROOT=… ./start.sh`  
  Enables auto-reload for local development.
- `./stop.sh`  
  Stops the orchestrator by killing the process bound to port 8000.

## Configuration & Runtime Notes
- `start.sh` sources a parent `.env` file if present.
- Required: `PROJECT_ROOT` (project root containing `.orchestra/artifacts/PLAN_STRATEGIST.yaml`).
- Common overrides: `WORKSPACE_DIR`, `TESTS_DIR`, `DOCS_DIR`, `ARTIFACTS_DIR`, `DOCS_POLICY_PATH`, `PLAN_PATH`, `OPENCODE_BASE_URL`, `MAX_CONCURRENCY`, `STATE_DB`, `LOG_DIR`, `OPENCODE_DIRECTORY`.
- Model pooling: `OPENCODE_MODEL_POOL` (comma-separated provider/model list; multiplies effective concurrency by pool size).
- Worktree overrides: `WORKTREE_STRATEGY`, `WORKTREE_ROOT`, `WORKTREE_BASE_BRANCH`, `WORKTREE_AUTO_MERGE`.
- OpenCode is expected at `http://127.0.0.1:4096`.

## Coding Style & Naming Conventions
- Python, 4-space indentation; keep imports grouped and ordered.
- Naming: `snake_case` for files/functions, `CapWords` for classes, `UPPER_SNAKE` for constants.
- Prefer explicit types on public functions and data models (see `api/app.py`).

## Testing Guidelines
- No automated tests currently live in this repo.
- If adding tests, follow `TESTS_DIR` (default `$PROJECT_ROOT/test`) and the tests manifest locations. Do not create a separate `tests/` directory unless `TESTS_DIR` points there.

## Commit & Pull Request Guidelines
- Git history is empty, so no established commit style yet.
- Use concise, imperative commit subjects (e.g., “Add scheduler backoff”) and describe behavior changes in the body or PR.
- PRs should include: purpose, relevant config/env changes, and any new endpoints or logs to verify.
