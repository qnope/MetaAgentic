"""Checks that the steps and transitions of a workflow fit together."""
from __future__ import annotations

from .steps import FinalStep, InitialStep, Step
from .steps import condition
from .steps.template import RESERVED
from .workflow_error import WorkflowError

Wiring = dict[str, dict[str, str]]


def validate_workflow(steps: dict[str, Step], wiring: Wiring) -> str:
    """Raises `WorkflowError` when the workflow is invalid, else returns the id of its
    initial step.

    `steps` maps each step id to its step; `wiring[step id][label]` is the id of the step
    the transition `label` leads to."""
    initial_step_id = find_initial_step_id(steps)
    final_step_ids = find_final_step_ids(steps)
    for step in steps.values():
        check_step_id_and_references(step, steps)
    check_wiring_names_known_steps(steps, wiring)
    for step in steps.values():
        check_transitions_of_step(step, steps, wiring, initial_step_id)
    check_final_step_is_reachable(wiring, initial_step_id, final_step_ids)
    return initial_step_id


def find_initial_step_id(steps: dict[str, Step]) -> str:
    initial_step_ids = [step.id for step in steps.values() if isinstance(step, InitialStep)]
    if len(initial_step_ids) != 1:
        raise WorkflowError(
            f"expected exactly one initial step, found {len(initial_step_ids)}")
    return initial_step_ids[0]


def find_final_step_ids(steps: dict[str, Step]) -> list[str]:
    final_step_ids = [step.id for step in steps.values() if isinstance(step, FinalStep)]
    if not final_step_ids:
        raise WorkflowError("no final step")
    return final_step_ids


def names_referenced_by(step: Step) -> set[str]:
    """Names a step reads: in its texts (prompts) and in its transition conditions."""
    names = set(step.references())
    for expression in step.conditions.values():
        names.update(condition.references(expression))
    return names


def check_step_id_and_references(step: Step, steps: dict[str, Step]) -> None:
    if step.id in RESERVED:
        raise WorkflowError(f"{step.id!r} is reserved (references), not a valid step id")
    unknown_names = sorted(names_referenced_by(step) - RESERVED - set(steps))
    if unknown_names:
        raise WorkflowError(
            f"step {step.id!r} references unknown step {unknown_names[0]!r}")


def check_wiring_names_known_steps(steps: dict[str, Step], wiring: Wiring) -> None:
    for step_id in wiring:
        if step_id not in steps:
            raise WorkflowError(f"transitions given for unknown step {step_id!r}")


def check_transitions_of_step(step: Step, steps: dict[str, Step], wiring: Wiring,
                              initial_step_id: str) -> None:
    wired_transitions = wiring.get(step.id, {})
    if isinstance(step, FinalStep):
        if step.transitions or wired_transitions:
            raise WorkflowError(f"final step {step.id!r} cannot have transitions")
        return
    if not step.transitions:
        raise WorkflowError(f"step {step.id!r} declares no transition")
    undeclared_labels = sorted(set(step.conditions) - set(step.transitions))
    if undeclared_labels:
        raise WorkflowError(
            f"step {step.id!r}: condition for undeclared label {undeclared_labels[0]!r}")
    if set(wired_transitions) != set(step.transitions):
        raise WorkflowError(
            f"step {step.id!r}: wired transitions {sorted(wired_transitions)} "
            f"do not match its declared ones {sorted(step.transitions)}")
    for label, target_step_id in wired_transitions.items():
        if target_step_id not in steps:
            raise WorkflowError(
                f"step {step.id!r}, transition {label!r}: unknown step {target_step_id!r}")
        if target_step_id == initial_step_id:
            raise WorkflowError(
                f"step {step.id!r}, transition {label!r}: "
                f"initial step {target_step_id!r} cannot have incoming transitions")


def check_final_step_is_reachable(wiring: Wiring, initial_step_id: str,
                                  final_step_ids: list[str]) -> None:
    reachable_step_ids = set()
    step_ids_to_visit = [initial_step_id]
    while step_ids_to_visit:
        step_id = step_ids_to_visit.pop()
        if step_id in reachable_step_ids:
            continue
        reachable_step_ids.add(step_id)
        step_ids_to_visit.extend(wiring.get(step_id, {}).values())
    if not reachable_step_ids.intersection(final_step_ids):
        raise WorkflowError("no final step is reachable from the initial step")
