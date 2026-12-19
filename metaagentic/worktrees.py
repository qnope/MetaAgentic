"""Git worktrees a run, or each run of a parallel_for_each, can work in.

A git worktree is another checkout of the same repository, in a folder of its own, on a
branch of its own: agents editing files in parallel no longer step on each other, and each
result stays on its branch, to be merged afterwards.

A worktree is named either by its folder (path, or folder name alone), or by its branch.
An existing worktree is used as it is, so a worktree the user already set up (dependencies
installed, build configured) can be chosen; a name naming none creates one, on a new branch
of that name (or on that branch if it exists without a worktree), in the folder
`<repository>.worktrees/<name>` next to the main checkout of the repository.
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass

# Suffix of the folder holding the worktrees created by MetaAgentic, next to the main
# checkout: `~/code/app` gets its worktrees in `~/code/app.worktrees/`.
WORKTREES_FOLDER_SUFFIX = ".worktrees"
# What a new worktree starts from: the commit checked out in the directory of the run.
DEFAULT_BASE = "HEAD"
# Prefix of the branches of the worktrees a parallel_for_each creates for its runs.
GENERATED_BRANCH_PREFIX = "metaagentic/"
RANDOM_SUFFIX_LENGTH = 4

# `git worktree add` writes in the shared `.git` folder: parallel runs of a for-each create
# their worktrees one at a time.
_creation_lock = threading.Lock()


class WorktreeError(ValueError):
    """A worktree that cannot be listed, found or created (not a git repository...)."""


@dataclass
class Worktree:
    path: str
    # Short name of the branch checked out (`feature/x`); None for a detached HEAD.
    branch: str | None
    head: str
    # The main checkout of the repository (the one holding the `.git` folder).
    is_main: bool = False

    def to_dict(self) -> dict:
        return {"path": self.path, "branch": self.branch, "head": self.head,
                "main": self.is_main}


def _git(directory: str, *arguments: str) -> str:
    """Runs `git -C directory arguments` and returns what it printed."""
    try:
        process = subprocess.run(["git", "-C", directory, *arguments], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError as error:
        raise WorktreeError("git is not installed (needed for worktrees)") from error
    if process.returncode != 0:
        message = process.stderr.strip() or process.stdout.strip()
        raise WorktreeError(f"git {' '.join(arguments)}: {message}")
    return process.stdout


def list_worktrees(directory: str) -> list[Worktree]:
    """The worktrees of the git repository holding `directory`, the main checkout first."""
    if not os.path.isdir(directory):
        raise WorktreeError(f"directory {directory!r} does not exist")
    try:
        porcelain = _git(directory, "worktree", "list", "--porcelain")
    except WorktreeError as error:
        raise WorktreeError(f"{directory!r} is not in a git repository ({error})") from error
    return _parse_porcelain(porcelain)


def _parse_porcelain(porcelain: str) -> list[Worktree]:
    """Reads `git worktree list --porcelain`: one block of `key value` lines per worktree,
    blocks separated by an empty line, the main checkout first."""
    worktrees = []
    for block in porcelain.strip().split("\n\n"):
        fields = {}
        for line in block.splitlines():
            key, _, value = line.partition(" ")
            fields[key] = value
        if "worktree" not in fields or "bare" in fields:
            continue
        branch = fields.get("branch")
        if branch and branch.startswith("refs/heads/"):
            branch = branch[len("refs/heads/"):]
        worktrees.append(Worktree(path=os.path.normpath(fields["worktree"]),
                                  branch=branch, head=fields.get("HEAD", ""),
                                  is_main=not worktrees))
    return worktrees


def find_worktree(directory: str, name: str) -> Worktree | None:
    """The worktree of the repository of `directory` named `name`: its path (absolute, or
    relative to `directory`), its folder name or its branch. None if there is none."""
    worktrees = list_worktrees(directory)
    wanted_path = _real_path(os.path.join(directory, os.path.expanduser(name)))
    for worktree in worktrees:
        if _real_path(worktree.path) == wanted_path:
            return worktree
    for worktree in worktrees:
        if worktree.branch == name:
            return worktree
    for worktree in worktrees:
        if os.path.basename(worktree.path) == name:
            return worktree
    return None


def _real_path(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def use_worktree(directory: str, name: str) -> tuple[Worktree, bool]:
    """The worktree named `name` of the repository of `directory`, created if there is
    none; returns (the worktree, whether it was created)."""
    name = name.strip()
    if not name:
        raise WorktreeError("the name of a worktree cannot be empty")
    with _creation_lock:
        existing_worktree = find_worktree(directory, name)
        if existing_worktree is not None:
            return existing_worktree, False
        return _create_worktree(directory, name), True


def create_new_worktree(directory: str, prefix: str) -> Worktree:
    """A new worktree, on a new branch `metaagentic/<prefix>-<time>-<random>`, starting from
    the commit checked out in `directory`."""
    unique_suffix = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:RANDOM_SUFFIX_LENGTH]}"
    with _creation_lock:
        return _create_worktree(directory,
                                f"{GENERATED_BRANCH_PREFIX}{prefix}-{unique_suffix}")


def _create_worktree(directory: str, branch: str) -> Worktree:
    try:
        _git(directory, "check-ref-format", "--branch", branch)
    except WorktreeError as error:
        raise WorktreeError(f"{branch!r} is not a valid branch name for a new worktree") \
            from error
    path = new_worktree_path(directory, branch)
    if os.path.exists(path):
        raise WorktreeError(f"cannot create the worktree {branch!r}: {path} already exists")
    if _branch_exists(directory, branch):
        _git(directory, "worktree", "add", path, branch)
    else:
        _git(directory, "worktree", "add", "-b", branch, path, DEFAULT_BASE)
    created_worktree = find_worktree(directory, path)
    if created_worktree is None:
        raise WorktreeError(f"git did not create the worktree {path}")
    return created_worktree


def _branch_exists(directory: str, branch: str) -> bool:
    try:
        _git(directory, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    except WorktreeError:
        return False
    return True


def new_worktree_path(directory: str, branch: str) -> str:
    """Folder of a new worktree of the repository of `directory`: next to its main checkout,
    in `<main checkout>.worktrees/`, named after the branch (`/` becomes `-`)."""
    main_checkout = list_worktrees(directory)[0].path
    folder_name = branch.replace("/", "-")
    return os.path.join(main_checkout + WORKTREES_FOLDER_SUFFIX, folder_name)


def same_place_in(worktree: Worktree, directory: str) -> str:
    """The folder of `worktree` matching `directory`: a run working in `repo/backend`
    works in `<worktree>/backend`, so its relative paths keep their meaning."""
    folder_in_repository = _git(directory, "rev-parse", "--show-prefix").strip()
    return os.path.normpath(os.path.join(worktree.path, folder_in_repository))
