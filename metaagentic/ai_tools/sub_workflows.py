"""Checks the sub-workflow files named by an edit (workflow steps, parallel_for_each with
`path`).

An AI editing a workflow must not point a step to a file that does not exist (e.g. a made-up
`workflow.json`). Such an edit is refused, and the error lists the workflow files the step
could use instead, so the AI picks the right one or asks the user.

Paths are resolved as when the workflow runs: `~` is expanded, a relative path is relative
to the directory of the edited workflow file. The paths that were already in the workflow
before the edit are not checked again (the designer gives new workflow steps a placeholder
`sub.json`), so an unrelated edit never fails because of them.
"""
from __future__ import annotations

import os
from pathlib import Path

from ..workflow import Workflow, WorkflowError

# At most this many workflow files are listed in the error.
MAX_CANDIDATES = 30
KINDS_LOADING_A_FILE = ("workflow", "parallel_for_each")
# The workflow files of the directory, and those of its direct subdirectories.
CANDIDATE_PATTERNS = ("*.json", "*/*.json")


def sub_workflow_paths(workflow: Workflow) -> set[str]:
    """The `path` of every workflow step and parallel_for_each step of `workflow`,
    including the steps inside its boxes."""
    paths = set()
    for step in workflow.steps.values():
        inline_workflow = getattr(step, "workflow", None)
        if isinstance(inline_workflow, Workflow):
            paths.update(sub_workflow_paths(inline_workflow))
        if step.kind in KINDS_LOADING_A_FILE and getattr(step, "path", ""):
            paths.add(step.path)
    return paths


def resolve(path: str, file: Path) -> Path:
    """The file `path` names when it is written in the workflow file `file`."""
    expanded_path = Path(os.path.expanduser(path))
    if not expanded_path.is_absolute():
        expanded_path = file.resolve().parent / expanded_path
    return expanded_path.resolve()


def candidates(file: Path) -> list[str]:
    """The workflow files a step of `file` could name: the `*.json` files of its directory
    and of its direct subdirectories, as relative paths. The file itself and hidden files
    and folders are left out."""
    directory = file.resolve().parent
    found_files = []
    for pattern in CANDIDATE_PATTERNS:
        for found_file in directory.glob(pattern):
            if not found_file.is_file() or found_file.resolve() == file.resolve():
                continue
            relative_parts = found_file.relative_to(directory).parts
            if any(part.startswith(".") for part in relative_parts):
                continue
            found_files.append(found_file)
    return [found_file.relative_to(directory).as_posix()
            for found_file in sorted(found_files)]


def check_new_paths(before: set[str], workflow: Workflow, file: Path) -> None:
    """Raises `WorkflowError` if `workflow` (the edited workflow, saved as `file`) names a
    sub-workflow file that was not named `before` the edit and that does not exist, is not
    a valid workflow or is `file` itself."""
    new_paths = sub_workflow_paths(workflow) - before
    for path in sorted(new_paths):
        sub_workflow_file = resolve(path, file)
        if sub_workflow_file == file.resolve():
            raise WorkflowError(f"sub-workflow {path!r} is the workflow being edited "
                                f"(reference cycle)")
        if not sub_workflow_file.is_file():
            raise WorkflowError(_missing_file_message(path, sub_workflow_file, file))
        try:
            Workflow.load(sub_workflow_file)
        except WorkflowError as error:
            raise WorkflowError(f"sub-workflow {path!r} ({sub_workflow_file}) is not a valid "
                                f"workflow: {error}") from error


def _missing_file_message(path: str, sub_workflow_file: Path, file: Path) -> str:
    message = (f"sub-workflow file {path!r} does not exist ({sub_workflow_file}; a relative "
               f"path is relative to the directory of the edited workflow, "
               f"{file.resolve().parent}). ")
    candidate_files = candidates(file)
    if not candidate_files:
        return message + ("There is no other workflow file there: ask the user which "
                          "workflow to run (or to create it); do not invent a file name.")
    listed_files = ", ".join(candidate_files[:MAX_CANDIDATES])
    if len(candidate_files) > MAX_CANDIDATES:
        listed_files += ", ..."
    return message + (f"Workflow files there: {listed_files}. Use one of them, or ask the "
                      f"user which workflow to run; do not invent a file name.")
