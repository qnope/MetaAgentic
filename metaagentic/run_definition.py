"""The definition of a workflow as the live view of a run draws it."""
from __future__ import annotations

import os

KINDS_LOADING_A_FILE = ("workflow", "parallel_for_each")


def expand(definition: dict, source: str | os.PathLike | None,
           files_being_expanded: tuple = ()) -> dict:
    """A copy of a workflow definition in which each sub-workflow loaded from a file (the
    `path` of a workflow step or of a parallel_for_each) is put inline under `workflow`,
    with the path of its file under `file`. The live view then draws the steps of the
    sub-workflow like those of a box.

    Relative paths are relative to the directory of `source`, the file holding the
    definition (as when the workflow runs). A file that cannot be loaded, or a workflow
    that ends up including itself, is left out and explained under `file_error`.

    `files_being_expanded` is only used by `expand` itself, to detect such cycles."""
    expanded_definition = dict(definition)
    expanded_definition["steps"] = [
        _expand_step(step, source, files_being_expanded)
        for step in definition.get("steps", [])]
    return expanded_definition


def _expand_step(step: dict, source, files_being_expanded: tuple) -> dict:
    # Imported here: `workflow.py` is not needed to import this module.
    from .workflow import Workflow
    expanded_step = dict(step)
    inline_workflow = step.get("workflow")
    if isinstance(inline_workflow, dict):
        expanded_step["workflow"] = expand(inline_workflow, source, files_being_expanded)
        return expanded_step
    if not step.get("path") or step.get("kind") not in KINDS_LOADING_A_FILE:
        return expanded_step
    file_path = _sub_workflow_file(step["path"], source)
    expanded_step["file"] = file_path
    if file_path in files_being_expanded:
        expanded_step["file_error"] = "reference cycle"
        return expanded_step
    try:
        sub_workflow_definition = Workflow.load(file_path).to_dict()
        expanded_step["workflow"] = expand(
            sub_workflow_definition, file_path, files_being_expanded + (file_path,))
    except Exception as error:
        # Shown in the live view. The run itself reports the error too.
        expanded_step["file_error"] = str(error)
    return expanded_step


def _sub_workflow_file(path: str, source) -> str:
    """The path of a sub-workflow file named `path` in the workflow file `source`."""
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        if source:
            start_directory = os.path.dirname(os.path.abspath(source))
        else:
            start_directory = os.getcwd()
        path = os.path.join(start_directory, path)
    return os.path.normpath(path)
