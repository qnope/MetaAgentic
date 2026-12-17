"""Extension point: plugins register new step kinds here, by `kind`."""
from __future__ import annotations

from .base import Step, StepError
from .condition import parse

_step_classes_by_kind: dict[str, type[Step]] = {}


def register_step(step_class: type[Step]) -> type[Step]:
    """Makes a step class known under its `kind`. Usable as a class decorator."""
    kind = step_class.kind
    if not kind:
        raise ValueError(f"{step_class.__name__} must define a non-empty `kind`")
    already_registered_class = _step_classes_by_kind.get(kind)
    if already_registered_class is not None and already_registered_class is not step_class:
        raise ValueError(f"step kind {kind!r} already registered")
    _step_classes_by_kind[kind] = step_class
    return step_class


def create_step(data: dict) -> Step:
    """Builds a step from its JSON object, e.g. {"kind": "script", "id": "s1", ...}."""
    step_id = data.get("id")
    if "kind" not in data:
        raise StepError(f"step {step_id!r} has no `kind`")
    fields_of_the_kind = dict(data)
    kind = fields_of_the_kind.pop("kind")
    transitions = fields_of_the_kind.pop("transitions", [])
    conditions = fields_of_the_kind.pop("conditions", {})
    _check_transitions(step_id, transitions)
    _check_conditions(step_id, conditions, transitions)
    if kind not in _step_classes_by_kind:
        known_kinds = ", ".join(sorted(_step_classes_by_kind))
        raise StepError(f"unknown step kind {kind!r} (known: {known_kinds})")
    step = _step_classes_by_kind[kind].from_dict(fields_of_the_kind)
    step.transitions = list(transitions)
    step.conditions = dict(conditions)
    return step


def _check_transitions(step_id, transitions) -> None:
    is_list_of_labels = (isinstance(transitions, list)
                         and all(isinstance(label, str) for label in transitions))
    if not is_list_of_labels or len(set(transitions)) != len(transitions):
        raise StepError(f"step {step_id!r}: `transitions` must be a list of unique labels")


def _check_conditions(step_id, conditions, transitions) -> None:
    is_map_of_expressions = (
        isinstance(conditions, dict)
        and all(isinstance(expression, str) and expression.strip()
                for expression in conditions.values()))
    if not is_map_of_expressions:
        raise StepError(f"step {step_id!r}: `conditions` must map labels to expressions")
    undeclared_labels = sorted(set(conditions) - set(transitions))
    if undeclared_labels:
        raise StepError(
            f"step {step_id!r}: condition for undeclared label {undeclared_labels[0]!r}")
    for expression in conditions.values():
        try:
            parse(expression)
        except StepError as error:
            raise StepError(f"step {step_id!r}: {error}") from None


def available_steps() -> list[str]:
    """The registered kinds of steps, sorted."""
    return sorted(_step_classes_by_kind)
