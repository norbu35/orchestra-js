from __future__ import annotations

import json
import logging
import re
import shlex
import subprocess
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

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
    def __init__(
        self,
        project_root: Path,
        config: WorktreeConfig,
        store: Store | None = None,
        docs_dir: Path | None = None,
    ) -> None:
        self.project_root = project_root
        self.config = config
        self.store = store
        self.docs_dir = docs_dir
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
        try:
            (mapped_docs / "changes").mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            self._log(
                "warn",
                "worktree.dir.failed",
                task_id,
                path=str(mapped_docs / "changes"),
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
            self._update_shared_docs_from_changes(task_id, repo_root)
            self._update_openapi_from_fragments(task_id, repo_root)
            self._update_config_from_fragments(task_id, repo_root)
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
        blocked_openapi = _detect_openapi_output_edits(status)
        if blocked_openapi:
            self._log(
                "error",
                "worktree.commit.failed",
                task_id,
                phase=phase,
                reason="direct edits to assembled OpenAPI spec are not allowed; use openapi/paths/<path>.yaml fragments",
                blocked_paths=blocked_openapi,
            )
            return False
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

    def prepare_integration(self, task_id: str, worktree_root: Path | None) -> MergeCheckResult:
        if not self.config.enabled or not worktree_root:
            return MergeCheckResult(ok=True)
        repo_root = _git_repo_root(self.project_root)
        if not repo_root:
            return MergeCheckResult(ok=True)
            
        branch = _task_branch(task_id)
        base_branch = _resolve_base_branch(repo_root, self.config.base_branch)

        if not _git_checkout(worktree_root, branch):
            reason = "failed to checkout task branch"
            self._log("error", "worktree.integrate.prepare.failed", task_id, reason=reason)
            return MergeCheckResult(ok=False, reason=reason)

        # Merge base into task. Allow conflicts to stay in the worktree.
        ok, stdout, stderr, exit_code = _git_merge_no_commit(worktree_root, base_branch)
        conflicts = _git_unmerged_files(worktree_root)
        
        if not ok and not conflicts:
             # Failed for reason other than conflicts (e.g. internal git error)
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
                context_event="worktree.integrate.prepare.failed",
                context_reason="git merge failed (no conflicts)",
            )
            return MergeCheckResult(ok=False, reason="git merge failed")

        self._log(
            "info", 
            "worktree.integrate.prepared", 
            task_id, 
            base_branch=base_branch, 
            conflicts_count=len(conflicts) if conflicts else 0
        )
        return MergeCheckResult(ok=True, conflicts=conflicts)

    def finalize_integration(self, task_id: str, worktree_root: Path | None) -> bool:
        if not self.config.enabled or not worktree_root:
            return True
        
        conflicts = _git_unmerged_files(worktree_root)
        if conflicts:
            self._log(
                "error", 
                "worktree.integrate.finalize.failed", 
                task_id, 
                reason="unresolved conflicts remain", 
                conflicts=conflicts
            )
            return False
            
        # Check if we are in a merge state
        if not (worktree_root / ".git" / "MERGE_HEAD").exists():
            # Maybe the agent aborted the merge? Or it was already clean?
            # If clean and no merge head, maybe we just need to commit normal changes?
            # But prepare_integration started a merge.
            pass

        if not _git_commit_merge(worktree_root):
             # Try normal commit if merge commit fails (e.g. if not in merge state)
            if not _git_commit_all(worktree_root, _phase_commit_message(task_id, "integrate")):
                self._log("error", "worktree.integrate.finalize.failed", task_id, reason="commit failed")
                return False

        self._log("info", "worktree.integrate.finalized", task_id)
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
            return worktree_path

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

    def _update_shared_docs_from_changes(self, task_id: str, repo_root: Path) -> None:
        docs_dir = self.docs_dir
        if docs_dir is None:
            docs_dir = repo_root / "docs"
        try:
            docs_dir = docs_dir.resolve()
        except Exception:
            docs_dir = Path(docs_dir)

        try:
            repo_root_resolved = repo_root.resolve()
        except Exception:
            repo_root_resolved = repo_root

        if not str(docs_dir).startswith(str(repo_root_resolved)):
            self._log(
                "warn",
                "docs.shared.update.skipped",
                task_id,
                reason="docs dir outside repo",
                docs_dir=str(docs_dir),
            )
            return

        changes_dir = docs_dir / "changes"
        if not changes_dir.exists():
            self._log(
                "info",
                "docs.shared.update.skipped",
                task_id,
                reason="no docs/changes directory",
                changes_dir=str(changes_dir),
            )
            return

        change_files = sorted(p for p in changes_dir.glob("*.md") if p.is_file())
        if not change_files:
            self._log(
                "info",
                "docs.shared.update.skipped",
                task_id,
                reason="no change files",
                changes_dir=str(changes_dir),
            )
            return
        entries_by_target: dict[Path, list[tuple[str, str]]] = {}
        for path in change_files:
            task_label = path.stem
            try:
                content = path.read_text(encoding="utf-8")
            except Exception as exc:
                self._log(
                    "warn",
                    "docs.shared.update.skipped",
                    task_id,
                    reason=f"failed to read {path.name}",
                    error=str(exc),
                )
                return
            content = content.strip()
            if not content:
                continue
            sections = _split_doc_sections(content, repo_root, docs_dir)
            if not sections:
                sections = {repo_root / "README.md": content}
            for target, body in sections.items():
                if not body.strip():
                    continue
                entries_by_target.setdefault(target, []).append((task_label, body.strip()))

        if not entries_by_target:
            self._log(
                "info",
                "docs.shared.update.skipped",
                task_id,
                reason="all change files empty",
                changes_dir=str(changes_dir),
            )
            return

        updated_files: list[Path] = []
        for target_path, entries in entries_by_target.items():
            strategy = _shared_doc_strategy(target_path)
            if strategy is None:
                self._log(
                    "info",
                    "docs.shared.update.skipped",
                    task_id,
                    reason="no strategy for target",
                    target=str(target_path),
                )
                continue
            if not str(target_path.resolve()).startswith(str(repo_root_resolved)):
                self._log(
                    "warn",
                    "docs.shared.update.skipped",
                    task_id,
                    reason="target outside repo",
                    target=str(target_path),
                )
                continue
            block = _render_doc_entries(entries)
            if not block:
                continue
            if strategy == "assemble":
                heading = "## Task Updates"
                marker_label = "TASK-UPDATES"
            else:
                heading = "## Task Updates"
                marker_label = "AUTO-UPDATES"
            try:
                updated = _write_doc_section(target_path, heading, marker_label, block)
            except Exception as exc:
                self._log(
                    "error",
                    "docs.shared.update.failed",
                    task_id,
                    reason="write failed",
                    target=str(target_path),
                    error=str(exc),
                )
                continue
            if updated:
                updated_files.append(target_path)
                self._log(
                    "info",
                    "docs.shared.updated",
                    task_id,
                    target=str(target_path),
                    change_count=len(entries),
                )

        if not updated_files:
            self._log(
                "info",
                "docs.shared.update.skipped",
                task_id,
                reason="no updates applied",
            )
            return

        if _git_status(repo_root):
            if _git_commit_all(repo_root, "docs: update shared docs"):
                self._log(
                    "info",
                    "docs.shared.updated",
                    task_id,
                    targets=[str(p) for p in updated_files],
                )
            else:
                self._log(
                    "error",
                    "docs.shared.update.failed",
                    task_id,
                    reason="commit failed",
                    targets=[str(p) for p in updated_files],
                )

    def _update_openapi_from_fragments(self, task_id: str, repo_root: Path) -> None:
        base_dir = repo_root / "openapi"
        base_path = base_dir / "base.yaml"
        if not base_path.exists():
            self._log(
                "info",
                "openapi.assemble.skipped",
                task_id,
                reason="base template missing",
                base_path=str(base_path),
            )
            return

        paths_dir = base_dir / "paths"
        if not paths_dir.exists():
            self._log(
                "info",
                "openapi.assemble.skipped",
                task_id,
                reason="paths directory missing",
                paths_dir=str(paths_dir),
            )
            return

        fragments = sorted(list(paths_dir.rglob("*.yml")) + list(paths_dir.rglob("*.yaml")))
        if not fragments:
            self._log(
                "info",
                "openapi.assemble.skipped",
                task_id,
                reason="no path fragments",
                paths_dir=str(paths_dir),
            )
            return

        try:
            base_doc = yaml.safe_load(base_path.read_text(encoding="utf-8"))
        except Exception as exc:
            self._log(
                "error",
                "openapi.assemble.failed",
                task_id,
                reason="failed to read base template",
                error=str(exc),
                base_path=str(base_path),
            )
            return
        if not isinstance(base_doc, dict):
            self._log(
                "error",
                "openapi.assemble.failed",
                task_id,
                reason="base template is not a mapping",
                base_path=str(base_path),
            )
            return

        base_paths = base_doc.get("paths")
        if base_paths is None:
            base_paths = {}
            base_doc["paths"] = base_paths
        if not isinstance(base_paths, dict):
            self._log(
                "error",
                "openapi.assemble.failed",
                task_id,
                reason="base template paths is not a mapping",
                base_path=str(base_path),
            )
            return

        conflicts: list[str] = []
        merged_any = False
        for fragment in fragments:
            try:
                payload = yaml.safe_load(fragment.read_text(encoding="utf-8"))
            except Exception as exc:
                self._log(
                    "warn",
                    "openapi.assemble.skipped",
                    task_id,
                    reason=f"failed to read fragment {fragment.name}",
                    error=str(exc),
                    fragment=str(fragment),
                )
                continue
            if not isinstance(payload, dict):
                self._log(
                    "warn",
                    "openapi.assemble.skipped",
                    task_id,
                    reason="fragment is not a mapping",
                    fragment=str(fragment),
                )
                continue

            rel = fragment.relative_to(paths_dir).with_suffix("")
            path_key = "/" + rel.as_posix().lstrip("/")

            current = base_paths.get(path_key)
            if current is None:
                current = {}
                base_paths[path_key] = current
            if not isinstance(current, dict):
                conflicts.append(f"{path_key} (existing path not a mapping)")
                continue

            for method, operation in payload.items():
                if not isinstance(method, str):
                    continue
                method_key = method.lower()
                if method_key in current:
                    conflicts.append(f"{path_key} {method_key}")
                    continue
                current[method_key] = operation
                merged_any = True

        if conflicts:
            self._log(
                "error",
                "openapi.assemble.failed",
                task_id,
                reason="conflicting path methods",
                conflicts=conflicts,
            )
            return

        if not merged_any:
            self._log(
                "info",
                "openapi.assemble.skipped",
                task_id,
                reason="no fragment changes applied",
            )
            return

        sorted_paths = {k: base_paths[k] for k in sorted(base_paths.keys())}
        base_doc["paths"] = sorted_paths

        output_path = _resolve_openapi_output_path(repo_root, base_dir)
        try:
            output_path.write_text(
                yaml.safe_dump(base_doc, sort_keys=False).rstrip() + "\n",
                encoding="utf-8",
            )
        except Exception as exc:
            self._log(
                "error",
                "openapi.assemble.failed",
                task_id,
                reason="failed to write openapi spec",
                error=str(exc),
                output_path=str(output_path),
            )
            return

        if _git_status(repo_root):
            if _git_commit_all(repo_root, "api: assemble openapi"):
                self._log(
                    "info",
                    "openapi.assemble.updated",
                    task_id,
                    output_path=str(output_path),
                    fragment_count=len(fragments),
                )
            else:
                self._log(
                    "error",
                    "openapi.assemble.failed",
                    task_id,
                    reason="commit failed",
                    output_path=str(output_path),
                )

    def _update_config_from_fragments(self, task_id: str, repo_root: Path) -> None:
        fragments_root = repo_root / "config" / "fragments"
        if not fragments_root.exists():
            self._log(
                "info",
                "config.assemble.skipped",
                task_id,
                reason="no config fragments directory",
                fragments_root=str(fragments_root),
            )
            return

        fragment_files = sorted(list(fragments_root.rglob("*.yml")) + list(fragments_root.rglob("*.yaml")) + list(fragments_root.rglob("*.json")))
        if not fragment_files:
            self._log(
                "info",
                "config.assemble.skipped",
                task_id,
                reason="no config fragments",
                fragments_root=str(fragments_root),
            )
            return

        targets: dict[Path, list[Path]] = {}
        for fragment in fragment_files:
            rel = fragment.relative_to(fragments_root)
            target = repo_root / "config" / rel
            targets.setdefault(target, []).append(fragment)

        updated_targets: list[Path] = []
        for target, fragments in targets.items():
            base_doc, base_format = _load_structured_file(target)
            if base_doc is None:
                base_doc = {}
            if not isinstance(base_doc, dict):
                self._log(
                    "error",
                    "config.assemble.failed",
                    task_id,
                    reason="base config is not a mapping",
                    target=str(target),
                )
                continue
            conflicts: list[str] = []
            merged_any = False
            for fragment in fragments:
                frag_doc, _fmt = _load_structured_file(fragment)
                if frag_doc is None:
                    continue
                if not isinstance(frag_doc, dict):
                    self._log(
                        "warn",
                        "config.assemble.skipped",
                        task_id,
                        reason="fragment not a mapping",
                        fragment=str(fragment),
                        target=str(target),
                    )
                    continue
                if _merge_mapping(base_doc, frag_doc, conflicts):
                    merged_any = True
            if conflicts:
                self._log(
                    "error",
                    "config.assemble.failed",
                    task_id,
                    reason="conflicting config keys",
                    conflicts=conflicts,
                    target=str(target),
                )
                continue
            if not merged_any:
                self._log(
                    "info",
                    "config.assemble.skipped",
                    task_id,
                    reason="no config changes applied",
                    target=str(target),
                )
                continue
            if not _write_structured_file(target, base_doc, base_format or _format_from_path(target)):
                self._log(
                    "error",
                    "config.assemble.failed",
                    task_id,
                    reason="failed to write config",
                    target=str(target),
                )
                continue
            updated_targets.append(target)

        if not updated_targets:
            return

        if _git_status(repo_root):
            if _git_commit_all(repo_root, "config: merge fragments"):
                self._log(
                    "info",
                    "config.assemble.updated",
                    task_id,
                    targets=[str(p) for p in updated_targets],
                )
            else:
                self._log(
                    "error",
                    "config.assemble.failed",
                    task_id,
                    reason="commit failed",
                    targets=[str(p) for p in updated_targets],
                )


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


def _extract_status_paths(status_lines: list[str]) -> list[str]:
    paths: list[str] = []
    for line in status_lines:
        if len(line) < 4:
            continue
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1].strip()
        paths.append(path)
    return paths


def _detect_openapi_output_edits(status_lines: list[str]) -> list[str]:
    output_paths = {
        "openapi.yaml",
        "openapi.yml",
        "openapi/openapi.yaml",
        "openapi/openapi.yml",
    }
    blocked: list[str] = []
    for path in _extract_status_paths(status_lines):
        normalized = path.replace("\\", "/").lstrip("./")
        if normalized in output_paths:
            blocked.append(normalized)
    return blocked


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


def _shared_doc_strategy(path: Path) -> str | None:
    name = path.name.lower()
    if name.startswith("readme"):
        return "assemble"
    if "changelog" in name or "history" in name or "release" in name:
        return "sectioned"
    if path.suffix.lower() in {".md", ".mdx", ".txt"}:
        return "sectioned"
    return None


def _render_doc_entries(entries: list[tuple[str, str]]) -> str:
    parts: list[str] = []
    for task_id, content in entries:
        text = content.strip()
        if not text:
            continue
        parts.append(f"### {task_id}\n\n{text}")
    return "\n\n".join(parts)


def _split_doc_sections(content: str, repo_root: Path, docs_dir: Path) -> dict[Path, str]:
    heading_re = re.compile(r"^#{1,6}\\s+(.+?)\\s*$")
    lines = content.splitlines()
    sections: list[tuple[Path, list[str]]] = []
    default_lines: list[str] = []
    current_target: Path | None = None
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_target, current_lines
        if current_target is not None:
            sections.append((current_target, current_lines))
            current_target = None
            current_lines = []

    for line in lines:
        match = heading_re.match(line)
        if match:
            label = match.group(1).strip()
            target = _resolve_doc_target(label, repo_root, docs_dir)
            if target is not None:
                flush()
                current_target = target
                current_lines = []
                continue
        if current_target is None:
            default_lines.append(line)
        else:
            current_lines.append(line)

    flush()

    result: dict[Path, str] = {}
    for target, body_lines in sections:
        body = "\n".join(body_lines).strip()
        if body:
            result[target] = body

    default_body = "\n".join(default_lines).strip()
    if default_body:
        result.setdefault(repo_root / "README.md", default_body)

    return result


def _resolve_doc_target(label: str, repo_root: Path, docs_dir: Path) -> Path | None:
    cleaned = label.strip().strip(":")
    if not cleaned:
        return None
    lower = cleaned.lower()
    if "/" in cleaned or cleaned.endswith((".md", ".mdx", ".txt")):
        return repo_root / cleaned
    if lower in {"readme", "readme.md"}:
        return repo_root / "README.md"
    if lower in {"changelog", "changelog.md", "history", "history.md", "releases", "release notes", "release-notes"}:
        for candidate in [
            docs_dir / "CHANGELOG.md",
            repo_root / "CHANGELOG.md",
            docs_dir / "HISTORY.md",
            repo_root / "HISTORY.md",
            docs_dir / "RELEASES.md",
            repo_root / "RELEASES.md",
        ]:
            if candidate.exists():
                return candidate
        return docs_dir / "CHANGELOG.md"
    if lower in {"index", "docs index", "docs/index.md", "documentation index"}:
        return docs_dir / "index.md"
    return None


def _write_doc_section(path: Path, heading: str, marker_label: str, block: str) -> bool:
    marker_start = f"<!-- ORCHESTRA:BEGIN {marker_label} -->"
    marker_end = f"<!-- ORCHESTRA:END {marker_label} -->"
    new_section = f"{heading}\n{marker_start}\n{block}\n{marker_end}"

    try:
        original = path.read_text(encoding="utf-8") if path.exists() else ""
    except Exception:
        original = ""

    if marker_start in original and marker_end in original:
        before, rest = original.split(marker_start, 1)
        _middle, after = rest.split(marker_end, 1)
        updated = f"{before}{new_section}{after}"
    else:
        separator = "\n\n" if original.strip() else ""
        updated = f"{original.rstrip()}{separator}{new_section}\n"

    if updated == original:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated, encoding="utf-8")
    return True


def _resolve_openapi_output_path(repo_root: Path, base_dir: Path) -> Path:
    for candidate in [repo_root / "openapi.yaml", repo_root / "openapi.yml"]:
        if candidate.exists():
            return candidate
    return base_dir / "openapi.yaml"


def _format_from_path(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return "json"
    return "yaml"


def _load_structured_file(path: Path) -> tuple[Any | None, str | None]:
    if not path.exists():
        return None, None
    fmt = _format_from_path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return None, fmt
    try:
        if fmt == "json":
            return json.loads(text), fmt
        return yaml.safe_load(text), fmt
    except Exception:
        return None, fmt


def _write_structured_file(path: Path, data: Any, fmt: str) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "json":
            payload = json.dumps(data, indent=2, ensure_ascii=True, sort_keys=True)
        else:
            payload = yaml.safe_dump(data, sort_keys=False).rstrip() + "\n"
        path.write_text(payload, encoding="utf-8")
        return True
    except Exception:
        return False


def _merge_mapping(base: dict[str, Any], fragment: dict[str, Any], conflicts: list[str], prefix: str = "") -> bool:
    merged = False
    for key, value in fragment.items():
        path = f"{prefix}{key}" if not prefix else f"{prefix}.{key}"
        if key not in base:
            base[key] = value
            merged = True
            continue
        current = base[key]
        if isinstance(current, dict) and isinstance(value, dict):
            if _merge_mapping(current, value, conflicts, path):
                merged = True
            continue
        if current == value:
            continue
        conflicts.append(path)
    return merged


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
