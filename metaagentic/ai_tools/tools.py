"""The ai_tools editing operations as plain functions, for the MCP server (`mcp_server.py`).

Each method of `WorkflowTools` loads the workflow file, applies one edit, saves the file
only if the result is valid, and returns a confirmation message. The edit applies to the
box selected by `path` (a chain of box ids; the top level when empty).

An invalid edit raises `WorkflowError` or `StepError` and leaves the file untouched. So does
an edit naming a sub-workflow file that does not exist (`sub_workflows.py`).

The docstring of each method is what the agent reads to know how to use the tool.

Keep in sync with the command-line scripts of this directory.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..steps import available_steps, create_step
from ..steps.script import SCRIPT_HELP
from ..workflow import Workflow, descend, move_step
from ..workflow_names import is_valid_workflow_name
from .sub_workflows import check_new_paths, sub_workflow_paths


class WorkflowTools:
    """The tools, bound to the workflow files they may edit:
    - `workflow`: the only file the tools edit (a chat bound to one workflow cannot touch
      another one);
    - `directory`: the tools take a workflow *name*, and edit the file
      `<directory>/<name>.json` (the workflows directory of the designer; `<folder>/<name>`
      for a workflow of one of its folders, `workflow_names.py`);
    - neither: each call gives the path of the file to edit."""

    def __init__(self, workflow: str | Path | None = None, directory: str | Path | None = None):
        if workflow and directory:
            raise ValueError("give `workflow` or `directory`, not both")
        self.workflow = Path(workflow).resolve() if workflow else None
        self.directory = Path(directory) if directory else None

    def _workflow_file(self, workflow: str | None) -> Path:
        """The file to edit for the `workflow` argument of a tool call."""
        if self.directory is not None:
            if not workflow or not is_valid_workflow_name(workflow):
                raise ValueError(f"give the name of a workflow of {self.directory} (`workflow`)")
            file = self.directory / f"{workflow}.json"
            if not file.is_file():
                raise ValueError(f"unknown workflow {workflow!r}")
            return file
        if self.workflow is None:
            if not workflow:
                raise ValueError("give the path of the workflow JSON file (`workflow`)")
            return Path(workflow)
        if workflow and Path(workflow).resolve() != self.workflow:
            raise ValueError(f"this server only edits {self.workflow}")
        return self.workflow

    def _edit(self, workflow: str | None, path: list[str] | None,
              edit: Callable[[Workflow], str], nested: bool = True) -> str:
        """Loads the workflow file, calls `edit` and saves the file.

        `edit(edited_workflow)` changes the workflow and returns a confirmation message.
        It receives the workflow selected by `path`, or the whole workflow when `nested`
        is false."""
        file = self._workflow_file(workflow)
        whole_workflow = Workflow.load(file)
        paths_before_the_edit = sub_workflow_paths(whole_workflow)
        if nested:
            edited_workflow = descend(whole_workflow, path or [])
        else:
            edited_workflow = whole_workflow
        message = edit(edited_workflow)
        check_new_paths(paths_before_the_edit, whole_workflow, Path(file))
        whole_workflow.save(file)
        return message

    # ---- Read

    def get_workflow(self, path: list[str] | None = None, workflow: str | None = None) -> str:
        """Return the workflow JSON (or the inline workflow of the box selected by `path`)."""
        return descend(Workflow.load(self._workflow_file(workflow)), path or []).to_json()

    def script_help(self) -> str:
        """Return what a Python script step can use without importing it: json, sys, the
        workflow `context` and the AgenticProject library (create_or_get_project, create_task,
        available_tasks, ...), with an example."""
        return SCRIPT_HELP

    def list_step_kinds(self) -> str:
        """Return the available step kinds, comma separated."""
        return ", ".join(available_steps())

    # ---- Steps

    def add_step(self, step: dict, transitions: dict[str, str] | None = None,
                 path: list[str] | None = None, workflow: str | None = None) -> str:
        """Add a step. `step` is its JSON object, e.g. {"kind": "script", "id": "lint",
        "script": "..."}; `transitions` wires its outgoing labels: {label: target step id}.
        A "workflow" step (or a parallel_for_each with `path`) must name an existing workflow
        file, relative to the edited workflow's directory: otherwise the error lists the
        workflow files found there; use one or ask the user, never invent a name."""
        def edit(edited_workflow):
            new_step = create_step(step)
            edited_workflow.add_step(new_step, transitions or {})
            return f"added step {new_step.id!r}"
        return self._edit(workflow, path, edit)

    def update_step(self, step_id: str, fields: dict, path: list[str] | None = None,
                    workflow: str | None = None) -> str:
        """Update kind-specific fields of a step, e.g. {"prompt": "..."}. `id`, `kind` and
        `transitions` cannot be changed here."""
        def edit(edited_workflow):
            edited_workflow.update_step(step_id, fields)
            return f"updated step {step_id!r}"
        return self._edit(workflow, path, edit)

    def change_step_kind(self, step_id: str, kind: str, fields: dict | None = None,
                         path: list[str] | None = None, workflow: str | None = None) -> str:
        """Change the kind of a step (e.g. script -> agentic), keeping its id and transitions.
        `fields` holds the new kind's options, e.g. {"prompt": "..."}."""
        def edit(edited_workflow):
            edited_workflow.change_step_kind(step_id, kind, fields or {})
            return f"step {step_id!r} is now of kind {kind!r}"
        return self._edit(workflow, path, edit)

    def rename_step(self, step_id: str, new_id: str, path: list[str] | None = None,
                    workflow: str | None = None) -> str:
        """Rename a step, updating the transitions and references that name it."""
        def edit(edited_workflow):
            edited_workflow.rename_step(step_id, new_id)
            return f"renamed step {step_id!r} to {new_id!r}"
        return self._edit(workflow, path, edit)

    def remove_step(self, step_id: str, path: list[str] | None = None,
                    workflow: str | None = None) -> str:
        """Remove a step with the transitions leaving it and those targeting it."""
        def edit(edited_workflow):
            edited_workflow.remove_step(step_id)
            return f"removed step {step_id!r}"
        return self._edit(workflow, path, edit)

    def move_step(self, step_id: str, path: list[str] | None = None,
                  dest: list[str] | None = None, new_id: str | None = None,
                  workflow: str | None = None) -> str:
        """Move a step to another level: `path` is the box chain it is in now, `dest` the box
        chain to move it to (empty: top level). Its transitions are dropped; in the new level
        it is wired to the final step. Initial and final steps cannot be moved."""
        def edit(edited_workflow):
            move_step(edited_workflow, path or [], dest or [], step_id, new_id)
            destination = "/".join(dest or []) or "top level"
            return f"moved step {step_id!r} to {destination!r}"
        return self._edit(workflow, None, edit, nested=False)

    # ---- Transitions

    def add_transition(self, step_id: str, label: str, target: str,
                       path: list[str] | None = None, workflow: str | None = None) -> str:
        """Add a transition `label` from a step to a target step."""
        def edit(edited_workflow):
            edited_workflow.add_transition(step_id, label, target)
            return f"added transition {step_id!r} --{label}--> {target!r}"
        return self._edit(workflow, path, edit)

    def update_transition(self, step_id: str, label: str, target: str,
                          path: list[str] | None = None, workflow: str | None = None) -> str:
        """Point an existing transition of a step to another target step."""
        def edit(edited_workflow):
            edited_workflow.retarget_transition(step_id, label, target)
            return f"transition {step_id!r} --{label}--> {target!r}"
        return self._edit(workflow, path, edit)

    def remove_transition(self, step_id: str, label: str, path: list[str] | None = None,
                          workflow: str | None = None) -> str:
        """Remove a transition `label` of a step."""
        def edit(edited_workflow):
            edited_workflow.remove_transition(step_id, label)
            return f"removed transition {label!r} of {step_id!r}"
        return self._edit(workflow, path, edit)

    def set_condition(self, step_id: str, label: str, condition: str = "",
                      path: list[str] | None = None, workflow: str | None = None) -> str:
        """Set the condition of transition `label` of a step, e.g. "review.score >= 7 and not
        review.blockers" (references: step ids, input, previous, history.<step id>). When the
        step does not set `transition` itself, the first label whose condition holds is
        emitted; a label without condition is the fallback. An empty condition removes it."""
        def edit(edited_workflow):
            edited_workflow.set_condition(step_id, label, condition)
            if condition.strip():
                return f"transition {label!r} of {step_id!r} now requires {condition!r}"
            return f"removed the condition of transition {label!r} of {step_id!r}"
        return self._edit(workflow, path, edit)

    # ---- Workflow

    def set_properties(self, name: str | None = None, max_steps: int | None = None,
                       path: list[str] | None = None, workflow: str | None = None) -> str:
        """Change the name and/or max_steps of the workflow (or of the box selected by `path`)."""
        if name is None and max_steps is None:
            raise ValueError("give name and/or max_steps")

        def edit(edited_workflow):
            if name is not None:
                edited_workflow.name = name
            if max_steps is not None:
                edited_workflow.max_steps = int(max_steps)
            return f"properties: name={edited_workflow.name!r} max_steps={edited_workflow.max_steps}"
        return self._edit(workflow, path, edit)

    # The names of the methods the MCP server exposes as tools.
    TOOLS = ("get_workflow", "list_step_kinds", "script_help",
             "add_step", "update_step", "change_step_kind", "rename_step", "remove_step",
             "move_step",
             "add_transition", "update_transition", "remove_transition", "set_condition",
             "set_properties")
