"""The editing operations the graph of the designer sends."""
from __future__ import annotations

from ..steps import create_step
from ..workflow import Workflow
from .store import ApiError


def apply_op(workflow: Workflow, operation: dict) -> None:
    """Applies one editing operation to `workflow`. There is one operation per editing
    method of `Workflow`: a new method must be added here."""
    operation_name = operation.get("op")
    if operation_name == "add_step":
        new_step = create_step(operation["step"])
        workflow.add_step(new_step, operation.get("wiring") or {})
    elif operation_name == "remove_step":
        workflow.remove_step(operation["step"])
    elif operation_name == "update_step":
        workflow.update_step(operation["step"], operation["fields"])
    elif operation_name == "rename_step":
        workflow.rename_step(operation["step"], operation["new_id"])
    elif operation_name == "change_step_kind":
        workflow.change_step_kind(operation["step"], operation["kind"],
                                  operation.get("fields"))
    elif operation_name == "add_transition":
        workflow.add_transition(operation["step"], operation["label"], operation["target"])
    elif operation_name == "remove_transition":
        workflow.remove_transition(operation["step"], operation["label"])
    elif operation_name == "retarget_transition":
        workflow.retarget_transition(operation["step"], operation["label"],
                                     operation["target"])
    elif operation_name == "set_condition":
        workflow.set_condition(operation["step"], operation["label"],
                               operation.get("condition"))
    elif operation_name == "set_properties":
        workflow.name = operation.get("name", workflow.name)
        workflow.max_steps = int(operation.get("max_steps", workflow.max_steps))
    else:
        raise ApiError(f"unknown operation {operation_name!r}")
