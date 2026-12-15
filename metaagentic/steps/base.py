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
DEBUG_KEY = "debug"  # shown by the runner while executing; stays in the output


class StepError(RuntimeError):
    """Raised when a step fails or is misconfigured."""


class Step(ABC):
    """Takes the previous step's output (a dict) as `input`, returns its own output (a dict).

    Steps hold no shared state: data flows through transitions only.
    """

    #: Name used as `"kind"` in workflow JSON.
    kind: str = ""

    # Designer metadata, for kinds the designer does not know (plugins) ----------------------
    #: Fields edited in the step settings: `[name]` (one line) or `[name, "text" | "json" |
    #: "schema"]`. None: the designer shows no field (built-in kinds have their own list).
    ui_fields: list[list[str]] | None = None
    #: Fields of a new step of this kind (added from the palette or by changing its kind).
    ui_defaults: dict[str, Any] = {}
    #: Short description of the kind's fields, given to the designer chat's agent.
    ai_description: str = ""

    def __init__(self, id: str):
        if not id:
            raise ValueError(f"{type(self).__name__}: `id` must be non-empty")
        self.id = id
        #: Transitions this step can emit: plain labels. The workflow maps them to targets.
        self.transitions: list[str] = []
        #: Optional condition per label (`condition.py`): when the step does not set
        #: `transition` itself, the first label (in declared order) whose condition holds is
        #: emitted; a label without condition is the fallback.
        self.conditions: dict[str, str] = {}

    @abstractmethod
    def run(self, input: Data, context: dict | None = None) -> Data:
        """`context` holds the outputs that `{{...}}` references can read (see `template.py`):
        the latest output of each step of the workflow by id, `input` and `previous`. It is
        None when the step runs on its own."""

    def references(self) -> set[str]:
        """Names (step ids, `input`, `previous`) its texts reference. Override when it has any."""
        return set()

    def rename_reference(self, old: str, new: str) -> None:
        """Makes its references to step `old` point to `new`. Override with `references`."""

    def options(self) -> dict[str, Any]:
        """Kind-specific JSON fields (inverse of `from_dict`). Override when a step has any."""
        return {}

    def to_dict(self) -> dict[str, Any]:
        """Workflow JSON object of this step (inverse of `create_step`)."""
        out: dict[str, Any] = {"kind": self.kind, "id": self.id}
        if self.transitions:
            out["transitions"] = list(self.transitions)
        if self.conditions:
            out["conditions"] = dict(self.conditions)
        return {**out, **self.options()}

    @classmethod
    def output_fields(cls, data: dict) -> list[str] | None:
        """Keys a step built from the JSON object `data` puts in its output, offered by the
        designer as references (`{{id.field}}`). None: the default (`json_schema` properties,
        else `output`)."""
        return None

    @classmethod
    def from_dict(cls, data: dict) -> "Step":
        """Build from a workflow JSON object (without the `kind` key)."""
        try:
            return cls(**data)
        except TypeError as e:
            raise StepError(f"{cls.kind} step {data.get('id')!r}: {e}") from e
