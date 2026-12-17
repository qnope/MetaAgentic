"""Step interface: a single node of a workflow."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

# The data passed from a step to the next one: a dictionary that can be written as JSON.
Data = dict[str, Any]

# Key under which plain-text results are stored (agent answer, script output).
OUTPUT_KEY = "output"

# Key a step sets in its output to choose which of its transitions to emit. It is removed
# before the output is passed on. Optional when the step has a single transition.
TRANSITION_KEY = "transition"

# Key of a value shown while the workflow runs. It stays in the output.
DEBUG_KEY = "debug"


class StepError(RuntimeError):
    """Raised when a step fails or is badly configured."""


class Step(ABC):
    """Takes the output of the previous step (a dict) as `input` and returns its own output
    (a dict). Steps share no hidden state: data only flows through transitions."""

    # Name used as `"kind"` in the workflow JSON.
    kind: str = ""

    def __init__(self, id: str):
        if not id:
            raise ValueError(f"{type(self).__name__}: `id` must be non-empty")
        self.id = id
        # Labels of the transitions this step can emit. The workflow says where they lead.
        self.transitions: list[str] = []
        # Optional condition per label (see `condition.py`). When the step does not choose
        # its transition itself, the first label whose condition holds is emitted.
        self.conditions: dict[str, str] = {}

    @abstractmethod
    def run(self, input: Data, context: dict | None = None) -> Data:
        """Runs the step. `context` holds what `{{...}}` references can read (see
        `template.py`). It is None when the step runs outside a workflow."""

    def references(self) -> set[str]:
        """Names (step ids, `input`, `previous`) the texts of the step reference."""
        return set()

    def rename_reference(self, old: str, new: str) -> None:
        """Makes the references to step `old` point to step `new`."""

    def options(self) -> dict[str, Any]:
        """The JSON fields specific to this kind of step."""
        return {}

    def to_dict(self) -> dict[str, Any]:
        """The JSON object of this step in a workflow (the inverse of `create_step`)."""
        step_data: dict[str, Any] = {"kind": self.kind, "id": self.id}
        if self.transitions:
            step_data["transitions"] = list(self.transitions)
        if self.conditions:
            step_data["conditions"] = dict(self.conditions)
        step_data.update(self.options())
        return step_data

    @classmethod
    def from_dict(cls, data: dict) -> "Step":
        """Builds the step from its JSON object (without the `kind` key)."""
        try:
            return cls(**data)
        except TypeError as error:
            raise StepError(f"{cls.kind} step {data.get('id')!r}: {error}") from error
