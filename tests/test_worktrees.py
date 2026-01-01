import shutil
import tempfile
import unittest
from pathlib import Path
import subprocess
import os

# Mock the Store and Config for testing
class MockStore:
    def add_log_event(self, level, event, task_id, **fields):
        print(f"[{level}] {event} {task_id} {fields}")

class TestWorktreeManager(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp())
        self.repo_root = self.test_dir / "repo"
        self.worktrees_root = self.test_dir / "worktrees"
        self.repo_root.mkdir()
        self.worktrees_root.mkdir()

        # Initialize a git repo
        subprocess.run(["git", "init", "-b", "main"], cwd=self.repo_root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "you@example.com"], cwd=self.repo_root, check=True)
        subprocess.run(["git", "config", "user.name", "Your Name"], cwd=self.repo_root, check=True)
        (self.repo_root / "readme.txt").write_text("initial")
        subprocess.run(["git", "add", "."], cwd=self.repo_root, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=self.repo_root, check=True, capture_output=True)

        # Setup WorktreeManager
        from orchestrator.engine.worktrees import WorktreeManager, WorktreeConfig
        self.config = WorktreeConfig(
            enabled=True,
            root=self.worktrees_root,
            base_branch="main",
            auto_merge=True
        )
        self.store = MockStore()
        self.manager = WorktreeManager(self.repo_root, self.config, self.store)

    def tearDown(self):
        shutil.rmtree(self.test_dir)

    def test_prepare_and_finalize(self):
        task_id = "task-1"
        # Prepare
        tw = self.manager.prepare_task(task_id, self.repo_root, self.repo_root, self.repo_root)
        self.assertIsNotNone(tw.root)
        self.assertTrue((tw.root / ".git").exists())
        
        # Verify branch created
        result = subprocess.run(["git", "branch"], cwd=self.repo_root, capture_output=True, text=True)
        self.assertIn(f"task/{task_id}", result.stdout)

        # Make a change
        (tw.root / "newfile.txt").write_text("content")
        
        # Finalize
        success = self.manager.finalize_task(task_id)
        self.assertTrue(success)
        
        # Verify merged
        self.assertTrue((self.repo_root / "newfile.txt").exists())
        
        # Verify branch deleted
        result = subprocess.run(["git", "branch"], cwd=self.repo_root, capture_output=True, text=True)
        self.assertNotIn(f"task/{task_id}", result.stdout)

    def test_stale_worktree_cleanup(self):
        # Manually create a stale worktree entry
        task_id = "stale-task"
        worktree_path = self.worktrees_root / task_id
        # We simulate a "dead" worktree by creating the folder but not registering it properly or messing it up
        # Actually, let's use the manager to create it, then delete the folder manually
        self.manager.prepare_task(task_id, self.repo_root, self.repo_root, self.repo_root)
        shutil.rmtree(worktree_path)
        
        # Now git worktree list should show it as 'prunable' or broken
        # Run prune
        self.manager.prune_worktrees()
        
        # Verify it's gone from git list
        res = subprocess.run(["git", "-C", str(self.repo_root), "worktree", "list"], capture_output=True, text=True)
        self.assertNotIn(str(worktree_path), res.stdout)

if __name__ == "__main__":
    unittest.main()
