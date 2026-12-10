"""The git worktrees of the child runs. Standard library only.

The child run `<run>/<item>` of a "for each" state with `worktree: true` works in its own git worktree: the folder
`<project root>/.worktrees/<run>-<item>` on a new branch named after the child run. At the Final step of the child
run, the folder is removed and the branch kept: merging it is the job of the agents of the workflow.

API:
- `add(project, run)`: runs `git worktree add -b <run> .worktrees/<run with - for />` in `project`; returns the
  absolute path of the folder. Raises `WorktreeError` when git fails, for instance outside a git repository.
- `remove(project, path)`: runs `git worktree remove <path>` in `project`; the branch is kept. Raises
  `WorktreeError` when git fails, for instance on modified or untracked files in the folder.
- `discard(project, run, path)`: undoes `add`: removes the folder, its changes included, and deletes the branch.
"""
import subprocess
from pathlib import Path

FOLDER = ".worktrees"


class WorktreeError(Exception):
    """A git worktree that cannot be added or removed: its message says why."""


def add(project, run):
    """Adds the worktree of the run `run` on a new branch `run`: the absolute path of its folder."""
    folder = Path(project).resolve() / FOLDER / run.replace("/", "-")
    _git(project, f'cannot open the git worktree of the run "{run}"',
         "worktree", "add", "-b", run, str(folder.relative_to(Path(project).resolve())))
    return str(folder)


def remove(project, path):
    """Removes the worktree folder at `path`; its branch is kept."""
    _git(project, f"cannot remove the git worktree {path}", "worktree", "remove", str(path))


def discard(project, run, path):
    """Removes the worktree folder at `path` even with changes, and deletes its branch `run`."""
    _git(project, f"cannot remove the git worktree {path}", "worktree", "remove", "--force", str(path))
    _git(project, f'cannot delete the branch "{run}"', "branch", "-D", run)


def _git(project, failure, *args):
    try:
        subprocess.run(["git", *args], cwd=project, check=True, capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError) as error:
        reason = (getattr(error, "stderr", None) or str(error)).strip()
        raise WorktreeError(f"{failure}: {reason}") from error
