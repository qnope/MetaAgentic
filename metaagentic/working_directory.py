"""The directory the agents and scripts of a run work in.

A run works in its directory (`execute_workflow.py --directory`, which changes the current
directory of the process). The runs of a parallel_for_each can each work in a directory of
their own (a git worktree, `worktrees.py`): the process has a single current directory, so
this one is a context variable, which each thread of a for-each keeps for itself. Harnesses
(`command_runner.run_command`) and scripts (`ScriptStep`) are started in it.
"""
from __future__ import annotations

import contextlib
import contextvars
import os

# None: the current directory of the process.
_working_directory: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "working_directory", default=None)


def current_working_directory() -> str | None:
    """The directory harnesses and scripts are started in; None for the current directory
    of the process (`subprocess` takes None as "do not change it")."""
    return _working_directory.get()


def working_directory_path() -> str:
    """The absolute path of the directory harnesses and scripts are started in."""
    return current_working_directory() or os.getcwd()


@contextlib.contextmanager
def working_directory(path: str | os.PathLike):
    """Inside the block, harnesses and scripts are started in `path`."""
    token = _working_directory.set(os.path.abspath(os.fspath(path)))
    try:
        yield
    finally:
        _working_directory.reset(token)
