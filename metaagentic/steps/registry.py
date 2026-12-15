"""Extension point: plugins register new step kinds here by `kind`."""
from __future__ import annotations

from .base import Step, StepError
from .condition import parse

_REGISTRY: dict[str, type[Step]] = {}


def register_step(cls: type[Step]) -> type[Step]:
    if not cls.kind:
        raise ValueError(f"{cls.__name__} must define a non-empty `kind`")
    if cls.kind in _REGISTRY and _REGISTRY[cls.kind] is not cls:
        raise ValueError(f"step kind {cls.kind!r} already registered")
    _REGISTRY[cls.kind] = cls
    return cls


def create_step(data: dict) -> Step:
    """Build a step from its JSON object, e.g. {"kind": "script", "id": "s1", ...}."""
    if "kind" not in data:
        raise StepError(f"step {data.get('id')!r} has no `kind`")
    options = dict(data)
    kind = options.pop("kind")
    transitions = options.pop("transitions", [])
    if not (isinstance(transitions, list) and all(isinstance(t, str) for t in transitions)
            and len(set(transitions)) == len(transitions)):
        raise StepError(f"step {data.get('id')!r}: `transitions` must be a list of unique labels")
    conditions = options.pop("conditions", {})
    if not (isinstance(conditions, dict) and all(isinstance(c, str) and c.strip()
                                                 for c in conditions.values())):
        raise StepError(f"step {data.get('id')!r}: `conditions` must map labels to expressions")
    unknown = sorted(set(conditions) - set(transitions))
    if unknown:
        raise StepError(f"step {data.get('id')!r}: condition for undeclared label {unknown[0]!r}")
    for expression in conditions.values():
        try:
            parse(expression)
        except StepError as e:
            raise StepError(f"step {data.get('id')!r}: {e}") from None
    step = step_class(kind).from_dict(options)
    step.transitions = list(transitions)
    step.conditions = dict(conditions)
    return step


def step_class(kind: str) -> type[Step]:
    """The class registered for `kind`, loading the plugins first if it is unknown."""
    if kind not in _REGISTRY:
        _load_plugins()
    try:
        return _REGISTRY[kind]
    except KeyError:
        raise StepError(
            f"unknown step kind {kind!r} (known: {', '.join(sorted(_REGISTRY))})") from None


def available_steps() -> list[str]:
    _load_plugins()
    return sorted(_REGISTRY)


def _load_plugins() -> None:
    from ..plugins import load_plugins
    load_plugins()
