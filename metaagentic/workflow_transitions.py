"""Chooses which transition a step emits once it has run."""
from __future__ import annotations

from .steps import TRANSITION_KEY, Data, Step, StepError
from .steps import condition
from .workflow_error import WorkflowError


def choose_transition(step: Step, output: Data, context: dict | None = None
                      ) -> tuple[str, Data]:
    """Returns (label emitted by `step`, data to pass on).

    The data is the output without the reserved key `transition`. The label is, in this
    order: the one the step set under `transition`, the first declared label whose
    condition holds, the only label without condition (the fallback)."""
    data_to_pass_on = dict(output)
    label = data_to_pass_on.pop(TRANSITION_KEY, None)
    if label is None:
        label = first_label_whose_condition_holds(step, data_to_pass_on, context)
    if label is None:
        label = fallback_label(step)
    if label not in step.transitions:
        raise WorkflowError(f"step {step.id!r} emitted unknown transition {label!r} "
                            f"(known: {sorted(step.transitions)})")
    return label, data_to_pass_on


def first_label_whose_condition_holds(step: Step, step_data: Data,
                                      context: dict | None) -> str | None:
    """The first declared label whose condition is true, None if there is none. In the
    conditions, the step's own id gives `step_data`, its current output."""
    values_for_conditions = dict(context or {})
    values_for_conditions[step.id] = step_data
    for label in step.transitions:
        if label not in step.conditions:
            continue
        try:
            condition_holds = condition.evaluate(step.conditions[label], values_for_conditions)
        except StepError as error:
            raise WorkflowError(
                f"step {step.id!r}, transition {label!r}: {error}") from error
        if condition_holds:
            return label
    return None


def fallback_label(step: Step) -> str:
    """The only label of `step` without condition; an error if there is not exactly one."""
    labels_without_condition = [label for label in step.transitions
                                if label not in step.conditions]
    if len(labels_without_condition) == 1:
        return labels_without_condition[0]
    if step.conditions:
        raise WorkflowError(f"step {step.id!r}: no transition condition holds and there is "
                            f"no single fallback label")
    raise WorkflowError(f"step {step.id!r} must set {TRANSITION_KEY!r} "
                        f"(one of {sorted(step.transitions)})")
