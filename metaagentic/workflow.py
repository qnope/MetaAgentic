"""Workflow: steps connected by transitions."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable, Iterable

from .steps import TRANSITION_KEY, Data, FinalStep, InitialStep, Step, create_step


class WorkflowError(ValueError):
    """Raised when a workflow is invalid or fails at run time."""


class Workflow:
    """Starts at the single `InitialStep`, follows the transitions emitted by each step,
    ends on a `FinalStep` whose input is the result. Cycles are allowed (loops);
    `max_steps` bounds them.

    A step only declares the transition labels it can emit; the workflow wires them:
    `wiring[step_id][label] = target step id`.
    """

    def __init__(self, steps: Iterable[Step], wiring: dict[str, dict[str, str]],
                 name: str = "", max_steps: int = 1000):
        self.name = name
        self.max_steps = max_steps
        self.steps: dict[str, Step] = {}
        for step in steps:
            if step.id in self.steps:
                raise WorkflowError(f"duplicate step id {step.id!r}")
            self.steps[step.id] = step
        self.wiring = {sid: dict(labels) for sid, labels in wiring.items()}
        self._validate()

    def _validate(self) -> None:
        initials = [s.id for s in self.steps.values() if isinstance(s, InitialStep)]
        finals = [s.id for s in self.steps.values() if isinstance(s, FinalStep)]
        if len(initials) != 1:
            raise WorkflowError(f"expected exactly one initial step, found {len(initials)}")
        if not finals:
            raise WorkflowError("no final step")
        self.initial = initials[0]
        for sid in self.wiring:
            if sid not in self.steps:
                raise WorkflowError(f"transitions given for unknown step {sid!r}")
        for step in self.steps.values():
            wired = self.wiring.get(step.id, {})
            if step.id in finals:
                if step.transitions or wired:
                    raise WorkflowError(f"final step {step.id!r} cannot have transitions")
                continue
            if not step.transitions:
                raise WorkflowError(f"step {step.id!r} declares no transition")
            if set(wired) != set(step.transitions):
                raise WorkflowError(
                    f"step {step.id!r}: wired transitions {sorted(wired)} "
                    f"do not match its declared ones {sorted(step.transitions)}")
            for label, target in wired.items():
                if target not in self.steps:
                    raise WorkflowError(
                        f"step {step.id!r}, transition {label!r}: unknown step {target!r}")
                if target == self.initial:
                    raise WorkflowError(
                        f"step {step.id!r}, transition {label!r}: "
                        f"initial step {target!r} cannot have incoming transitions")
        reachable, todo = set(), [self.initial]
        while todo:
            sid = todo.pop()
            if sid not in reachable:
                reachable.add(sid)
                todo += self.wiring.get(sid, {}).values()
        if not reachable & set(finals):
            raise WorkflowError("no final step is reachable from the initial step")

    def next_step(self, step: Step, output: Data) -> tuple[str, Data]:
        """Resolve the transition emitted by `step`; returns (target id, data to pass on)."""
        label, data = self.resolve_transition(step, output)
        return self.wiring[step.id][label], data

    def resolve_transition(self, step: Step, output: Data) -> tuple[str, Data]:
        """Returns (label emitted by `step`, data to pass on without the reserved key)."""
        data = dict(output)
        label = data.pop(TRANSITION_KEY, None)
        if label is None:
            if len(step.transitions) != 1:
                raise WorkflowError(
                    f"step {step.id!r} must set {TRANSITION_KEY!r} "
                    f"(one of {sorted(step.transitions)})")
            label = step.transitions[0]
        if label not in step.transitions:
            raise WorkflowError(f"step {step.id!r} emitted unknown transition {label!r} "
                                f"(known: {sorted(step.transitions)})")
        return label, data

    def run(self, input: Data | None = None,
            on_event: Callable[[str, str, str | None, str | None], None] | None = None) -> Data:
        """Runs the workflow. `on_event(event, step_id, label, target)` is called with
        event "enter" before a step runs and "transition" after it emitted a label."""
        data: Data = dict(input or {})
        current = self.initial
        for _ in range(self.max_steps):
            step = self.steps[current]
            if on_event:
                on_event("enter", step.id, None, None)
            data = step.run(data)
            if isinstance(step, FinalStep):
                return data
            label, data = self.resolve_transition(step, data)
            current = self.wiring[step.id][label]
            if on_event:
                on_event("transition", step.id, label, current)
        raise WorkflowError(f"exceeded max_steps={self.max_steps} (infinite loop?)")

    @classmethod
    def from_dict(cls, data: dict) -> "Workflow":
        """JSON: {"name", "max_steps", "steps": [{"kind", "id", "transitions": [labels], ...}],
        "transitions": {step id: {label: target step id}}}."""
        if not isinstance(data, dict):
            raise WorkflowError("workflow must be a JSON object")
        extra = set(data) - {"name", "max_steps", "steps", "transitions"}
        if extra:
            raise WorkflowError(f"unknown workflow fields {sorted(extra)}")
        if "steps" not in data:
            raise WorkflowError("workflow has no `steps`")
        steps = [create_step(s) for s in data["steps"]]
        wiring = data.get("transitions", {})
        if not (isinstance(wiring, dict) and all(
                isinstance(m, dict) and all(isinstance(t, str) for t in m.values())
                for m in wiring.values())):
            raise WorkflowError("`transitions` must map step ids to {label: target step id}")
        return cls(steps, wiring, data.get("name", ""), data.get("max_steps", 1000))

    def to_dict(self) -> dict:
        """Inverse of `from_dict`."""
        return {"name": self.name, "max_steps": self.max_steps,
                "steps": [s.to_dict() for s in self.steps.values()],
                "transitions": {sid: dict(m) for sid, m in self.wiring.items()}}

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    def save(self, path: str | os.PathLike) -> None:
        Path(path).write_text(self.to_json() + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | os.PathLike) -> "Workflow":
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as e:
            raise WorkflowError(f"cannot read workflow file {str(path)!r}: {e}") from e
        try:
            return cls.from_json(text)
        except json.JSONDecodeError as e:
            raise WorkflowError(f"{str(path)!r} is not valid JSON: {e}") from e

    @classmethod
    def from_json(cls, text: str) -> "Workflow":
        return cls.from_dict(json.loads(text))
