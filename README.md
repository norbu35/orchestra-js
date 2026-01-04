## Orchestra Project Handoff

This repo is a multi-agent orchestration pipeline for software engineering. It includes:
- OpenCode agents (Oracle, Architect, Strategist, Artisan, Surveyor, etc.)
- A Python orchestrator that drives agents via the OpenCode Python SDK
- A React control panel

### Key Files / Paths
- `SPEC_ORACLE.yaml`: PRD artifact produced by Oracle (lives in `$PROJECT_ROOT/.orchestra/artifacts`).
- `DESIGN_ARCHITECT.yaml`: Design spec produced by Architect (lives in `$PROJECT_ROOT/.orchestra/artifacts`).
- `DOCS_POLICY_ARCHITECT.yaml`: Documentation policy produced by Architect (lives in `$PROJECT_ROOT/.orchestra/artifacts`).
- `PLAN_STRATEGIST.yaml`: Task plan produced by Strategist (lives in `$PROJECT_ROOT/.orchestra/artifacts`).
- `DOCS_SCRIBE.yaml`: Documentation summary produced by Scribe (lives in `$PROJECT_ROOT/.orchestra/artifacts/<task_id>/`).
- OpenCode agent prompts live outside this repo: `~/.config/opencode/agent/*.md`
- OpenCode config: `~/.config/opencode/opencode.jsonc`
- Global standards: `~/.config/opencode/AGENTS.md`

### Agents (Definitions live in `~/.config/opencode/agent/`)
Brief roles:
- Oracle: PRD interviewer → outputs `SPEC_ORACLE.yaml`.
- Architect: design spec author with gated decisions → outputs `DESIGN_ARCHITECT.yaml`.
- Architect also defines documentation policy → outputs `DOCS_POLICY_ARCHITECT.yaml`.
- Strategist: task planner → outputs `PLAN_STRATEGIST.yaml`.
- Artisan: implementer for assigned tasks.
- Surveyor: research subagent for PRD inputs.
- Inquisitor: code reviewer/QA (prompt may be empty).
- Surgeon: fixer for review findings (prompt may be empty).
- Saboteur: tester/adversarial QA (prompt may be empty).
- Scribe: documentation writer after QA → outputs `DOCS_SCRIBE.yaml`.

### Orchestrator Stack
Location: `~/Workspace/learning/agents/orchestra/`
Structure:
- `orchestrator/` (FastAPI + SQLite)
  - `app.py`: API endpoints:
    - `POST /api/plan/load` loads `PLAN_STRATEGIST.yaml` into SQLite
    - `POST /api/run` starts scheduler (async)
    - `POST /api/stop` stops scheduler
    - `GET /api/tasks` returns task list
    - `GET /api/logs` returns logs
  - `scheduler.py`: bounded concurrency scheduler with phase state machine.
  - `state_machine.py`: deterministic phase transitions driven by artifact YAMLs.
  - `artifacts.py`: artifact parsing/validation helpers.
  - `opencode_client.py`: OpenCode SDK client wrapper.
  - `prompts.py`: agent-specific prompt builder.
  - `store.py`: SQLite state + file logging to `logs/orchestrator.log`.
  - `requirements.txt`
  - `start.sh` / `stop.sh`
- `web/` (React + Vite)
  - Control panel with task list + logs
  - Polls `/api/tasks` and `/api/logs` every 2s

### Run Commands
Orchestrator:
```
cd orchestrator
./start.sh
```
Web UI:
```
cd web
npm install
npm run dev
```
Control panel: http://127.0.0.1:5173

### Known Behaviors / Constraints
- Orchestrator uses `/api/*` endpoints (FastAPI updated).
- SQLite state file: `orchestrator/state.db` (delete to reset).
- Logs written to `logs/orchestrator.log`.
- Start button: calls `/api/plan/load` then `/api/run` using `$PROJECT_ROOT/.orchestra/artifacts/PLAN_STRATEGIST.yaml`.
- If tasks aren't running, verify OpenCode at `127.0.0.1:4096`.
- Orchestrator runs a deterministic per-task loop: implement → review → patch → QA, using artifact files for state transitions.

### Design/Planning Guardrails
Oracle:
- No implementation decisions unless user explicitly states constraints.
- Must rephrase user input, avoid copying verbatim.
- Must write YAML only; confirmation checklist inside YAML.

Architect:
- Interview-style decisions (strict/guided/delegated).
- Must ask for missing vital design decisions before output.
- Must confirm inferred choices with user.

Strategist:
- No tool/library choices unless explicitly in design.
- No screen-by-screen tasks.
- Target 20–35 tasks.

### Ports
- OpenCode: 4096
- Orchestrator: 8000
- Web UI: 5173

### New Env Vars
- `ARTIFACTS_DIR`: artifact output directory (default `$PROJECT_ROOT/.orchestra/artifacts`)
- `WORKSPACE_DIR`: code workspace for agent output (default `$PROJECT_ROOT/src`)
- `TESTS_DIR`: tests directory path (default `$PROJECT_ROOT/test`). Use only this directory for tests; do not create `tests/` unless `TESTS_DIR` points there.
- `DOCS_DIR`: documentation directory path (default `$PROJECT_ROOT/docs`)
- `DOCS_POLICY_PATH`: documentation policy path (default `$PROJECT_ROOT/.orchestra/artifacts/DOCS_POLICY_ARCHITECT.yaml`)
- `MAX_PHASE_ATTEMPTS`: max retries per phase (default 3)
- `WORKTREE_STRATEGY`: set to `per_task` to isolate tasks in git worktrees (default `per_task`)
- `WORKTREE_ROOT`: worktree directory root (default `$PROJECT_ROOT/.orchestra/worktrees`)
- `WORKTREE_BASE_BRANCH`: base branch used to create worktrees (default `main`)
- `WORKTREE_AUTO_MERGE`: auto-merge task branches into base (default `true`)
- `OPENCODE_DIRECTORY`: working directory for OpenCode sessions (default `$WORKSPACE_DIR`)
- `OPENCODE_MODEL_POOL`: optional comma-separated provider/model list (e.g. `zai-coding-plan/glm-4.7,openai/gpt-4o`); multiplies effective concurrency by pool size.
- `OPENCODE_WAIT_SECONDS`: polling window for agent completion (default 120)
- `OPENCODE_TIMEOUT`: request timeout for OpenCode SDK (default 600)

### Pending / Optional
- Add stop.sh at repo root (exists for orchestrator + general stop.sh in root).
