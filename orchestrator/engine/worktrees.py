from __future__ import annotations

import logging
import shlex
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


@dataclass(frozen=True)
class MergeCheckResult:
    ok: bool
    reason: str | None = None
    conflicts: list[str] | None = None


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
                if not _git_commit_all(worktree_root, _phase_commit_message(task_id, "finalize")):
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

            ok, stdout, stderr, exit_code = _git_merge(repo_root, branch)
            if not ok:
                conflicts = _git_unmerged_files(repo_root)
                self._log_command_result(
                    task_id,
                    command=_format_command([
                        "git",
                        "-C",
                        str(repo_root),
                        "merge",
                        "--no-ff",
                        "--no-edit",
                        branch,
                    ]),
                    cwd=repo_root,
                    exit_code=exit_code,
                    stdout=stdout,
                    stderr=stderr,
                    context_event="worktree.merge.failed",
                    context_reason="merge conflict or merge failed",
                    conflicts=conflicts or None,
                )
                if conflicts:
                    resolved = _attempt_auto_resolve_merge(repo_root, branch, conflicts)
                    if resolved:
                        if not _git_commit_merge(repo_root):
                            self._log("error", "worktree.merge.failed", task_id, reason="merge commit failed")
                            _git_merge_abort(repo_root)
                            return False
                        self._log(
                            "info",
                            "worktree.merge.auto_resolved",
                            task_id,
                            base_branch=base_branch,
                            branch=branch,
                            conflicts=conflicts,
                        )
                        _git_worktree_remove(repo_root, worktree_root)
                        _git_branch_delete(repo_root, branch)
                        return True
                self._log(
                    "error",
                    "worktree.merge.failed",
                    task_id,
                    reason="merge conflict or merge failed",
                    conflicts=conflicts or None,
                )
                _git_merge_abort(repo_root)
                return False

            _git_worktree_remove(repo_root, worktree_root)
            _git_branch_delete(repo_root, branch)
            self._log("info", "worktree.merged", task_id, base_branch=base_branch, branch=branch)
            return True

    def commit_phase(self, task_id: str, phase: str, worktree_root: Path | None) -> bool:
        if not self.config.enabled or not worktree_root:
            return True
        if not (worktree_root / ".git").exists():
            self._log("warn", "worktree.commit.skipped", task_id, reason="git repository not found")
            return True
        status = _git_status(worktree_root)
        if not status:
            self._log("info", "worktree.no_changes", task_id, phase=phase)
            return True
        if not _git_commit_all(worktree_root, _phase_commit_message(task_id, phase)):
            self._log("error", "worktree.commit.failed", task_id, phase=phase)
            return False
        self._log("info", "worktree.phase.committed", task_id, phase=phase)
        return True

    def preflight_merge(self, task_id: str, worktree_root: Path | None) -> MergeCheckResult:
        if not self.config.enabled or not worktree_root:
            return MergeCheckResult(ok=True)
        repo_root = _git_repo_root(self.project_root)
        if not repo_root:
            return MergeCheckResult(ok=True)
        base_status = _git_status(repo_root)
        if base_status:
            reason = "base repo has uncommitted changes"
            self._log(
                "error",
                "worktree.merge.preflight.failed",
                task_id,
                reason=reason,
                uncommitted_changes=base_status,
            )
            return MergeCheckResult(ok=False, reason=reason)

        branch = _task_branch(task_id)
        base_branch = _resolve_base_branch(repo_root, self.config.base_branch)

        if not _git_branch_exists(repo_root, branch):
            return MergeCheckResult(ok=True)

        # Preflight by merging base into task branch. Conflicts here imply conflicts on final merge.
        worktree_status = _git_status(worktree_root)
        if worktree_status:
            reason = "task worktree has uncommitted changes"
            self._log(
                "error",
                "worktree.merge.preflight.failed",
                task_id,
                reason=reason,
                uncommitted_changes=worktree_status,
            )
            return MergeCheckResult(ok=False, reason=reason)
        if not _git_checkout(worktree_root, branch):
            reason = "failed to checkout task branch"
            self._log("error", "worktree.merge.preflight.failed", task_id, reason=reason)
            return MergeCheckResult(ok=False, reason=reason)

        ok, stdout, stderr, exit_code = _git_merge_no_commit(worktree_root, base_branch)
        conflicts = _git_unmerged_files(worktree_root) if not ok else []
        _git_merge_abort(worktree_root)

        if not ok:
            reason = "merge conflict with base branch"
            self._log_command_result(
                task_id,
                command=_format_command([
                    "git",
                    "-C",
                    str(worktree_root),
                    "merge",
                    "--no-ff",
                    "--no-commit",
                    base_branch,
                ]),
                cwd=worktree_root,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                context_event="worktree.merge.preflight.failed",
                context_reason=reason,
                conflicts=conflicts or None,
            )
            self._log(
                "error",
                "worktree.merge.preflight.failed",
                task_id,
                reason=reason,
                conflicts=conflicts or None,
            )
            return MergeCheckResult(ok=False, reason=reason, conflicts=conflicts or None)

        self._log("info", "worktree.merge.preflight.succeeded", task_id, base_branch=base_branch)
        return MergeCheckResult(ok=True)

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

    def _log_command_result(
        self,
        task_id: str | None,
        *,
        command: str,
        cwd: Path,
        exit_code: int,
        stdout: str,
        stderr: str,
        context_event: str | None = None,
        context_reason: str | None = None,
        conflicts: list[str] | None = None,
    ) -> None:
        level = "error" if exit_code != 0 else "info"
        status = "failed" if exit_code != 0 else "succeeded"
        payload: dict[str, Any] = {
            "tool": "git",
            "command": command,
            "cwd": str(cwd),
            "exit_code": exit_code,
            "stdout": stdout,
            "stderr": stderr,
            "step": "worktree",
            "message": f"git command {status} (exit {exit_code})",
        }
        if context_event:
            payload["context_event"] = context_event
        if context_reason:
            payload["context_reason"] = context_reason
        if conflicts:
            payload["conflicts"] = conflicts
        self._log(level, "tool.command.result", task_id, **payload)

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


def _git_merge(repo_root: Path, branch: str) -> tuple[bool, str, str, int]:
    args = ["git", "-C", str(repo_root), "merge", "--no-ff", "--no-edit", branch]
    code, stdout, stderr = _run_git(args)
    return code == 0, stdout, stderr, code


def _git_merge_no_commit(repo_root: Path, branch: str) -> tuple[bool, str, str, int]:
    args = ["git", "-C", str(repo_root), "merge", "--no-ff", "--no-commit", branch]
    code, stdout, stderr = _run_git(args)
    return code == 0, stdout, stderr, code


def _git_merge_abort(repo_root: Path) -> None:
    _run_git(["git", "-C", str(repo_root), "merge", "--abort"])


def _git_commit_merge(repo_root: Path) -> bool:
    code, _stdout, _stderr = _run_git([
        "git",
        "-C",
        str(repo_root),
        "-c",
        "user.name=Orchestra",
        "-c",
        "user.email=orchestra@local",
        "commit",
        "--no-edit",
    ])
    return code == 0


def _git_commit_all(repo_root: Path, message: str) -> bool:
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
        message,
    ])
    return code == 0


def _git_status(repo_root: Path) -> list[str]:
    code, stdout, _stderr = _run_git(["git", "-C", str(repo_root), "status", "--porcelain=v1"])
    if code != 0:
        return []
    return [line.rstrip() for line in stdout.splitlines() if line.strip()]


def _git_unmerged_files(repo_root: Path) -> list[str]:
    conflicts = []
    for line in _git_status(repo_root):
        if len(line) < 3:
            continue
        status = line[:2]
        path = line[3:]
        if status in {"UU", "AA", "DD", "AU", "UA"}:
            conflicts.append(path)
    return conflicts


def _format_command(args: list[str]) -> str:
    return " ".join(shlex.quote(arg) for arg in args)


def _phase_commit_message(task_id: str, phase: str) -> str:
    return f"task: {task_id} ({phase})"


def _attempt_auto_resolve_merge(repo_root: Path, branch: str, conflicts: list[str]) -> bool:
    if not conflicts:
        return False

    doc_paths = [p for p in conflicts if _is_doc_path(p)]
    migration_paths = [p for p in conflicts if _is_migration_path(p)]
    other_paths = [p for p in conflicts if p not in doc_paths and p not in migration_paths]

    if other_paths:
        return False

    if doc_paths:
        _run_git(["git", "-C", str(repo_root), "checkout", "--theirs", "--", *doc_paths])
        _run_git(["git", "-C", str(repo_root), "add", "--", *doc_paths])

    if migration_paths:
        if not _resolve_migration_conflicts(repo_root, branch, migration_paths):
            return False

    return True


def _is_doc_path(path: str) -> bool:
    lower = path.lower()
    if lower.startswith("docs/"):
        return True
    if lower.startswith("readme"):
        return True
    return lower.endswith((".md", ".mdx", ".txt"))


def _is_migration_path(path: str) -> bool:
    return path.startswith("migrations/") and path.endswith(".sql")


def _resolve_migration_conflicts(repo_root: Path, branch: str, conflicts: list[str]) -> bool:
    status_lines = {line[3:]: line[:2] for line in _git_status(repo_root) if len(line) >= 3}
    migrations_dir = repo_root / "migrations"
    if not migrations_dir.exists():
        migrations_dir.mkdir(parents=True, exist_ok=True)

    for path in conflicts:
        if status_lines.get(path) != "AA":
            return False
        theirs_content = _git_show_file(repo_root, branch, path)
        if theirs_content is None:
            return False
        new_path = _next_migration_path(migrations_dir, Path(path).name)
        try:
            (repo_root / new_path).write_text(theirs_content, encoding="utf-8")
        except Exception:
            return False
        _run_git(["git", "-C", str(repo_root), "checkout", "--ours", "--", path])
        _run_git(["git", "-C", str(repo_root), "add", "--", path, str(new_path)])
    return True


def _git_show_file(repo_root: Path, branch: str, path: str) -> str | None:
    code, stdout, _stderr = _run_git(["git", "-C", str(repo_root), "show", f"{branch}:{path}"])
    if code != 0:
        return None
    return stdout


def _next_migration_path(migrations_dir: Path, original_name: str) -> Path:
    prefix, sep, rest = original_name.partition("_")
    width = len(prefix) if prefix.isdigit() else 3
    max_num = 0
    for file in migrations_dir.glob("*.sql"):
        name = file.name
        head, _, _tail = name.partition("_")
        if head.isdigit():
            max_num = max(max_num, int(head))
    next_num = max_num + 1
    suffix = rest if sep else original_name
    candidate = f"{next_num:0{width}d}_{suffix}"
    new_path = migrations_dir / candidate
    while new_path.exists():
        next_num += 1
        candidate = f"{next_num:0{width}d}_{suffix}"
        new_path = migrations_dir / candidate
    return new_path.relative_to(migrations_dir.parent)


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
