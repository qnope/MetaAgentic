"""Step interface: a single node of a workflow."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

#: Data flowing between steps: a JSON-serializable dictionary.
Data = dict[str, Any]

#: Key under which plain-text results are stored (agent answer, script stdout, human reply).
OUTPUT_KEY = "output"


#: Key a step sets in its output to pick which of its `transitions` to emit (removed before
#: the output is passed on). Optional when the step has a single transition.
TRANSITION_KEY = "transition"


class StepError(RuntimeError):
    """Raised when a step fails or is misconfigured."""


class Step(ABC):
    """Takes the previous step's output (a dict) as `input`, returns its own output (a dict).

    Steps hold no shared state: data flows through transitions only.
    """

    #: Name used as `"kind"` in workflow JSON.
    kind: str = ""

    def __init__(self, id: str):
        if not id:
            raise ValueError(f"{type(self).__name__}: `id` must be non-empty")
        self.id = id
        #: Transitions this step can emit: plain labels. The workflow maps them to targets.
        self.transitions: list[str] = []

    @abstractmethod
    def run(self, input: Data) -> Data: ...

    def options(self) -> dict[str, Any]:
        """Kind-specific JSON fields (inverse of `from_dict`). Override when a step has any."""
        return {}

    def to_dict(self) -> dict[str, Any]:
        """Workflow JSON object of this step (inverse of `create_step`)."""
        out: dict[str, Any] = {"kind": self.kind, "id": self.id}
        if self.transitions:
            out["transitions"] = list(self.transitions)
        return {**out, **self.options()}

    @classmethod
    def from_dict(cls, data: dict) -> "Step":
        """Build from a workflow JSON object (without the `kind` key)."""
        try:
            return cls(**data)
        except TypeError as e:
            raise StepError(f"{cls.kind} step {data.get('id')!r}: {e}") from e
