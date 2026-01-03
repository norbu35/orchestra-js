from __future__ import annotations

import logging
import subprocess
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from infra.store import Store

logger = logging.getLogger("orchestrator.worktrees")


@dataclass(frozen=True)
class WorktreeConfig:
    enabled: bool
    root: Path
    base_branch: str
    auto_merge: bool


@dataclass(frozen=True)
class TaskWorktree:
    root: Path | None
    workspace_dir: Path
    tests_dir: Path
    docs_dir: Path
    opencode_directory: Path


class WorktreeManager:
    def __init__(self, project_root: Path, config: WorktreeConfig, store: Store | None = None) -> None:
        self.project_root = project_root
        self.config = config
        self.store = store
        self._lock = threading.Lock()
        self._initialized = False

    def initialize(self) -> None:
        """Initialize worktrees. Call this after store is ready."""
        if self._initialized:
            return
        self._initialized = True
        if self.config.enabled:
            self.prune_worktrees()

    def prune_worktrees(self) -> None:
        """Prune stale git worktrees."""
        repo_root = _git_repo_root(self.project_root)
        if repo_root:
            logger.debug("Pruning git worktrees")
            self._log("info", "worktree.prune.started", None)
            _run_git(["git", "-C", str(repo_root), "worktree", "prune"])
            self._log("info", "worktree.prune.completed", None)

    def cleanup_task(self, task_id: str) -> None:
        """Forcefully remove a task's worktree and branch."""
        if not self.config.enabled:
            return
        repo_root = _git_repo_root(self.project_root)
        if not repo_root:
            return
        
        worktree_path = self.config.root / task_id
        branch = _task_branch(task_id)
        
        with self._lock:
            # Force remove worktree if git knows about it
            _git_worktree_remove(repo_root, worktree_path)
            
            # Force remove directory if it still exists (e.g. wasn't a valid worktree or git failed)
            if worktree_path.exists():
                try:
                    shutil.rmtree(worktree_path)
                except Exception as exc:
                    self._log("warn", "worktree.cleanup.failed", task_id, path=str(worktree_path), error=str(exc))

            if _git_branch_exists(repo_root, branch):
                _git_branch_delete(repo_root, branch)
            
            self.prune_worktrees()
            self._log("info", "worktree.cleaned", task_id)

    def prepare_task(self, task_id: str, workspace_dir: Path, tests_dir: Path, docs_dir: Path) -> TaskWorktree:
        if not self.config.enabled:
            self._log("info", "worktree.preparing.disabled", task_id)
            return TaskWorktree(None, workspace_dir, tests_dir, docs_dir, workspace_dir)
        repo_root = _git_repo_root(self.project_root)
        if not repo_root:
            self._log("warn", "worktree.preparing.no_repo", task_id)
            return TaskWorktree(None, workspace_dir, tests_dir, docs_dir, workspace_dir)
        self._log("info", "worktree.preparing", task_id, config_root=str(self.config.root))
        worktree_root = self._ensure_worktree(repo_root, task_id)
        if not worktree_root:
            return TaskWorktree(None, workspace_dir, tests_dir, docs_dir, workspace_dir)
        mapped_workspace = _remap_path(workspace_dir, self.project_root, worktree_root)
        mapped_tests = _remap_path(tests_dir, self.project_root, worktree_root)
        mapped_docs = _remap_path(docs_dir, self.project_root, worktree_root)
        for directory in (mapped_workspace, mapped_tests, mapped_docs):
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                self._log(
                    "warn",
                    "worktree.dir.failed",
                    task_id,
                    path=str(directory),
                    error=str(exc),
                )
        self._log("info", "worktree.prepared", task_id, worktree_root=str(worktree_root))
        return TaskWorktree(worktree_root, mapped_workspace, mapped_tests, mapped_docs, mapped_workspace)

    def finalize_task(self, task_id: str) -> bool:
        if not self.config.enabled or not self.config.auto_merge:
            return True
        repo_root = _git_repo_root(self.project_root)
        if not repo_root:
            self._log("warn", "worktree.merge.skipped", task_id, reason="git repository not found")
            return True
        worktree_root = self.config.root / task_id
        if not worktree_root.exists():
            return True

        with self._lock:
            branch = _task_branch(task_id)
            base_branch = _resolve_base_branch(repo_root, self.config.base_branch)

            status = _git_status(worktree_root)
            if status:
                if not _git_commit_all(worktree_root, task_id):
                    self._log("error", "worktree.commit.failed", task_id)
                    return False
            else:
                self._log("info", "worktree.no_changes", task_id)

            if _git_status(repo_root):
                self._log("error", "worktree.merge.failed", task_id, reason="repo has uncommitted changes")
                return False

            if not _git_checkout(repo_root, base_branch):
                self._log("error", "worktree.merge.failed", task_id, reason="failed to checkout base branch")
                return False

            if not _git_merge(repo_root, branch):
                self._log("error", "worktree.merge.failed", task_id, reason="merge conflict or merge failed")
                return False

            _git_worktree_remove(repo_root, worktree_root)
            _git_branch_delete(repo_root, branch)
            self._log("info", "worktree.merged", task_id, base_branch=base_branch, branch=branch)
            return True

    def _ensure_worktree(self, repo_root: Path, task_id: str) -> Path | None:
        worktree_root = self.config.root
        worktree_path = worktree_root / task_id
        branch = _task_branch(task_id)
        base_branch = _resolve_base_branch(repo_root, self.config.base_branch)
        worktree_root.mkdir(parents=True, exist_ok=True)

        with self._lock:
            if worktree_path.exists():
                if _is_worktree_path(repo_root, worktree_path) or (worktree_path / ".git").exists():
                    self._log("info", "worktree.reused", task_id, path=str(worktree_path))
                    self._ensure_worktree_dirs(worktree_path)
                    return worktree_path
                self._log("error", "worktree.collision", task_id, path=str(worktree_path), reason="directory exists but is not a worktree")
                return None

            if _git_branch_exists(repo_root, branch):
                ok, stderr = _git_worktree_add(repo_root, worktree_path, branch)
            else:
                ok, stderr = _git_worktree_add(repo_root, worktree_path, branch, base_branch)
            if not ok:
                self._log(
                    "error",
                    "worktree.create.failed",
                    task_id,
                    path=str(worktree_path),
                    reason=stderr or "git worktree add failed",
                )
                return None

            self._log(
                "info",
                "worktree.created",
                task_id,
                path=str(worktree_path),
                branch=branch,
                base_branch=base_branch,
            )
            self._ensure_worktree_dirs(worktree_path)
            return worktree_path

    def _ensure_worktree_dirs(self, worktree_path: Path) -> None:
        """Ensure workspace, tests, and docs directories exist in worktree."""
        dirs = ["src", "test", "docs"]
        for d in dirs:
            dir_path = worktree_path / d
            if not dir_path.exists():
                try:
                    dir_path.mkdir(parents=True, exist_ok=True)
                    self._log("debug", "worktree.dir.created", None, path=str(dir_path))
                except Exception as exc:
                    self._log("warn", "worktree.dir.failed", None, path=str(dir_path), error=str(exc))

    def _log(self, level: str, event: str, task_id: str | None = None, **fields: Any) -> None:
        if self.store:
            self.store.add_log_event(level, event, task_id, **fields)


def _task_branch(task_id: str) -> str:
    return f"task/{task_id}"


def _remap_path(path: Path, project_root: Path, worktree_root: Path) -> Path:
    try:
        rel = path.relative_to(project_root)
    except Exception:
        return path
    return worktree_root / rel


def _git_repo_root(start_dir: Path) -> Path | None:
    code, stdout, _stderr = _run_git(["git", "-C", str(start_dir), "rev-parse", "--show-toplevel"])
    if code != 0 or not stdout.strip():
        return None
    return Path(stdout.strip())


def _git_branch_exists(repo_root: Path, branch: str) -> bool:
    code, _stdout, _stderr = _run_git([
        "git",
        "-C",
        str(repo_root),
        "show-ref",
        "--verify",
        f"refs/heads/{branch}",
    ])
    return code == 0


def _resolve_base_branch(repo_root: Path, preferred: str) -> str:
    if _git_branch_exists(repo_root, preferred):
        if _git_branch_has_commits(repo_root, preferred):
            return preferred
    code, stdout, _stderr = _run_git([
        "git",
        "-C",
        str(repo_root),
        "rev-parse",
        "--abbrev-ref",
        "HEAD",
    ])
    if code == 0 and stdout.strip():
        return stdout.strip()
    return preferred


def _git_branch_has_commits(repo_root: Path, branch: str) -> bool:
    code, _stdout, _stderr = _run_git([
        "git",
        "-C",
        str(repo_root),
        "rev-list",
        "--count",
        f"refs/heads/{branch}",
    ])
    return code == 0 and int(_stdout.strip() or 0) > 0


def _git_worktree_add(
    repo_root: Path,
    path: Path,
    branch: str,
    base_branch: str | None = None,
) -> tuple[bool, str]:
    args = ["git", "-C", str(repo_root), "worktree", "add"]
    if base_branch:
        args.extend(["-b", branch])
    args.append(str(path))
    if base_branch:
        args.append(base_branch)
    else:
        args.append(branch)
    code, _stdout, _stderr = _run_git(args)
    return code == 0, _stderr.strip()


def _git_worktree_remove(repo_root: Path, path: Path) -> None:
    _run_git(["git", "-C", str(repo_root), "worktree", "remove", "--force", str(path)])


def _git_branch_delete(repo_root: Path, branch: str) -> None:
    _run_git(["git", "-C", str(repo_root), "branch", "-D", branch])


def _git_checkout(repo_root: Path, branch: str) -> bool:
    code, _stdout, _stderr = _run_git(["git", "-C", str(repo_root), "checkout", branch])
    return code == 0


def _git_merge(repo_root: Path, branch: str) -> bool:
    code, _stdout, _stderr = _run_git(["git", "-C", str(repo_root), "merge", "--no-ff", "--no-edit", branch])
    return code == 0


def _git_commit_all(repo_root: Path, task_id: str) -> bool:
    _run_git(["git", "-C", str(repo_root), "add", "-A"])
    code, _stdout, _stderr = _run_git([
        "git",
        "-C",
        str(repo_root),
        "-c",
        "user.name=Orchestra",
        "-c",
        "user.email=orchestra@local",
        "commit",
        "-m",
        f"task: {task_id}",
    ])
    return code == 0


def _git_status(repo_root: Path) -> list[str]:
    code, stdout, _stderr = _run_git(["git", "-C", str(repo_root), "status", "--porcelain=v1"])
    if code != 0:
        return []
    return [line.rstrip() for line in stdout.splitlines() if line.strip()]


def _is_worktree_path(repo_root: Path, path: Path) -> bool:
    code, stdout, _stderr = _run_git(["git", "-C", str(repo_root), "worktree", "list", "--porcelain"])
    if code != 0:
        return False
    for line in stdout.splitlines():
        if line.startswith("worktree "):
            current = line.split(" ", 1)[1].strip()
            if current == str(path):
                return True
    return False


def _run_git(args: list[str]) -> tuple[int, str, str]:
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
        )
        return result.returncode, result.stdout, result.stderr
    except FileNotFoundError:
        return 127, "", "git not found"
