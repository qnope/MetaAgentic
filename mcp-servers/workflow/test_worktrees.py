"""Tests of worktrees.py: the git worktree of a child run."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from worktrees import WorktreeError, add, discard, remove  # noqa: E402


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, text=True).stdout


def git_repo(folder):
    """Makes `folder` a git repository with one commit."""
    git(folder, "init", "-q")
    git(folder, "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-q", "--allow-empty",
        "-m", "start")


def branches(folder):
    return git(folder, "branch", "--format=%(refname:short)").split()


class WorktreesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name).resolve() / "project"
        self.project.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    # B12
    def test_add_creates_the_folder_on_the_branch_of_the_run_and_returns_its_absolute_path(self):
        git_repo(self.project)
        path = add(self.project, "feat/T1")
        folder = self.project / ".worktrees" / "feat-T1"
        self.assertEqual(path, str(folder))
        self.assertTrue(folder.is_dir())
        self.assertIn("feat/T1", branches(self.project))
        self.assertEqual(git(folder, "rev-parse", "--abbrev-ref", "HEAD").strip(), "feat/T1")

    def test_add_in_a_folder_that_is_not_a_git_repository_is_an_error(self):
        with self.assertRaises(WorktreeError) as caught:
            add(self.project, "feat/T1")
        self.assertIn("feat/T1", str(caught.exception))
        self.assertFalse((self.project / ".worktrees" / "feat-T1").exists())

    # B13
    def test_remove_deletes_the_folder_and_keeps_the_branch(self):
        git_repo(self.project)
        path = add(self.project, "feat/T1")
        remove(self.project, path)
        self.assertFalse(Path(path).exists())
        self.assertIn("feat/T1", branches(self.project))

    def test_discard_deletes_the_folder_with_its_untracked_files_and_the_branch(self):
        git_repo(self.project)
        path = add(self.project, "feat/T1")
        (Path(path) / "untracked.txt").write_text("work", encoding="utf-8")
        discard(self.project, "feat/T1", path)
        self.assertFalse(Path(path).exists())
        self.assertNotIn("feat/T1", branches(self.project))


if __name__ == "__main__":
    unittest.main()
