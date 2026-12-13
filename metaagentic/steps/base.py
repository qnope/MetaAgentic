"""Step interface: a single node of a workflow."""
from __future__ import annotations

from abc import ABC, abstractmethod


class StepError(RuntimeError):
    """Raised when a step fails or is misconfigured."""


class Step(ABC):
    """Takes the previous step's output as `input`, returns its own output.

    Steps hold no shared state: data flows through transitions only.
    """

    #: Name used as `"kind"` in workflow JSON.
    kind: str = ""

    def __init__(self, id: str):
        if not id:
            raise ValueError(f"{type(self).__name__}: `id` must be non-empty")
        self.id = id

    @abstractmethod
    def run(self, input: str) -> str: ...

    @classmethod
    def from_dict(cls, data: dict) -> "Step":
        """Build from a workflow JSON object (without the `kind` key)."""
        try:
            return cls(**data)
        except TypeError as e:
            raise StepError(f"{cls.kind} step {data.get('id')!r}: {e}") from e
