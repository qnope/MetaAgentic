"""Check of the sub-workflow files named by an edit (workflow steps, parallel_for_each with `path`).

An AI editing a workflow must not point a step to a file that does not exist (e.g. a made-up
`workflow.json`): the edit is refused with the workflow files it could use instead, so it
looks for the right one or asks the user. Paths are resolved as at run time: `~` expanded,
relative to the directory of the edited workflow file. Paths that were already in the workflow
before the edit are not checked again (the designer gives new workflow steps a placeholder
`sub.json`), so an unrelated edit never fails because of them.
"""
from __future__ import annotations

import os
from pathlib import Path

from ..workflow import Workflow, WorkflowError

#: At most this many candidate files are listed in the error.
MAX_CANDIDATES = 30


def sub_workflow_paths(wf: Workflow) -> set[str]:
    """The `path` of every workflow / parallel_for_each step of `wf`, boxes included."""
    paths = set()
    for step in wf.steps.values():
        inner = getattr(step, "workflow", None)
        if isinstance(inner, Workflow):
            paths |= sub_workflow_paths(inner)
        if step.kind in ("workflow", "parallel_for_each") and getattr(step, "path", ""):
            paths.add(step.path)
    return paths


def resolve(path: str, file: Path) -> Path:
    """`path` as it is resolved at run time when the workflow is the file `file`."""
    p = Path(os.path.expanduser(path))
    if not p.is_absolute():
        p = file.resolve().parent / p
    return p.resolve()


def candidates(file: Path) -> list[str]:
    """Workflow files (`*.json`) of the edited file's directory and its subdirectories (one
    level), as relative paths a step could use; the edited file itself is left out."""
    base = file.resolve().parent
    found = sorted(p for pattern in ("*.json", "*/*.json") for p in base.glob(pattern)
                   if p.is_file() and p.resolve() != file.resolve()
                   and not any(part.startswith(".") for part in p.relative_to(base).parts))
    return [p.relative_to(base).as_posix() for p in found]


def check_new_paths(before: set[str], wf: Workflow, file: Path) -> None:
    """Raises `WorkflowError` if `wf` (the edited workflow, saved as `file`) names a
    sub-workflow file that was not named `before` the edit and that does not exist, cannot be
    loaded or is `file` itself."""
    for path in sorted(sub_workflow_paths(wf) - before):
        resolved = resolve(path, file)
        if resolved == file.resolve():
            raise WorkflowError(f"sub-workflow {path!r} is the workflow being edited "
                                f"(reference cycle)")
        if not resolved.is_file():
            raise WorkflowError(_missing(path, resolved, file))
        try:
            Workflow.load(resolved)
        except WorkflowError as e:
            raise WorkflowError(f"sub-workflow {path!r} ({resolved}) is not a valid "
                                f"workflow: {e}") from e


def _missing(path: str, resolved: Path, file: Path) -> str:
    message = (f"sub-workflow file {path!r} does not exist ({resolved}; a relative path is "
               f"relative to the directory of the edited workflow, {file.resolve().parent}). ")
    found = candidates(file)
    if found:
        listed = ", ".join(found[:MAX_CANDIDATES]) + (", ..." if len(found) > MAX_CANDIDATES else "")
        return message + (f"Workflow files there: {listed}. Use one of them, or ask the user "
                          f"which workflow to run; do not invent a file name.")
    return message + ("There is no other workflow file there: ask the user which workflow to "
                      "run (or to create it); do not invent a file name.")
