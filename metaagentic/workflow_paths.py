"""Where the files of sub-workflows are looked for.

A workflow can name another workflow file (`WorkflowStep`, `parallel_for_each`). A relative
path is relative to the directory of the workflow file being run, so a set of workflow files
can be moved together.
"""
from __future__ import annotations

import contextlib
import contextvars
import os
from pathlib import Path

# Directory of the workflow file being run (None when the workflow does not come from a
# file). It is a context variable, so each thread of a parallel_for_each keeps its own.
_base_directory: contextvars.ContextVar[Path | None] = contextvars.ContextVar(
    "base_directory", default=None)


@contextlib.contextmanager
def base_directory(directory: Path | None):
    """Inside the block, relative sub-workflow paths are relative to `directory`.
    With None, the base directory in use is kept."""
    if directory is None:
        yield
        return
    token = _base_directory.set(directory)
    try:
        yield
    finally:
        _base_directory.reset(token)


def resolve_path(path: str | os.PathLike) -> Path:
    """Absolute path of a sub-workflow file named in a workflow.

    `~` is expanded. An absolute path is kept. A relative path is relative to the directory
    of the workflow file being run, else to the current directory."""
    expanded_path = Path(os.path.expanduser(os.fspath(path)))
    if expanded_path.is_absolute():
        return expanded_path.resolve()
    start_directory = _base_directory.get() or Path.cwd()
    return (start_directory / expanded_path).resolve()
