"""Steps running a nested workflow: `BoxStep` (inline) and `WorkflowStep` (from a file)."""
from __future__ import annotations

import contextlib
import contextvars

from .. import events
from .base import Data, Step, StepError
from .registry import register_step

#: Files of the `WorkflowStep`s being run, to detect reference cycles.
_RUNNING: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar("_running", default=())


@register_step
class BoxStep(Step):
    """Runs a workflow defined inline (`workflow`: a workflow JSON object with its own
    initial and final steps). Its input feeds the inner initial step; the inner final
    step's output is this step's output (which may set `transition`, like any step)."""
    kind = "box"

    def __init__(self, id: str, workflow: dict):
        super().__init__(id)
        from ..workflow import Workflow, WorkflowError  # circular import
        try:
            self.workflow = Workflow.from_dict(workflow)
        except (WorkflowError, StepError) as e:
            raise StepError(f"box step {id!r}: {e}") from e

    def options(self) -> dict:
        return {"workflow": self.workflow.to_dict()}

    def run(self, input: Data, context: dict | None = None) -> Data:
        with events.scope(self.id):
            return self.workflow.run(input)


@register_step
class WorkflowStep(Step):
    """Runs another workflow, loaded from the JSON file `path` (reusable across workflows).
    `~` is expanded; a relative path is relative to the directory of the workflow file
    holding this step (the current directory if it was not loaded from a file), so a set
    of workflows can be moved together. A reference cycle is an error."""
    kind = "workflow"

    def __init__(self, id: str, path: str):
        super().__init__(id)
        if not path:
            raise StepError(f"workflow step {id!r}: `path` must be non-empty")
        self.path = path

    def options(self) -> dict:
        return {"path": self.path}

    def run(self, input: Data, context: dict | None = None) -> Data:
        with load_workflow(self.id, self.path) as workflow, events.scope(self.id):
            return workflow.run(input)


@contextlib.contextmanager
def load_workflow(step_id: str, path: str):
    """Loads the workflow file `path` for step `step_id` (resolved by `resolve_path`:
    relative to the workflow file being run) and marks it as running while the block runs
    (a file that is already running is a reference cycle). Code run in other threads must
    copy the context (`contextvars.copy_context`) inside the block."""
    from ..workflow import Workflow, WorkflowError, resolve_path  # circular import
    resolved = str(resolve_path(path))
    stack = _RUNNING.get()
    if resolved in stack:
        raise StepError(f"step {step_id!r}: reference cycle "
                        f"{' -> '.join(stack + (resolved,))}")
    token = _RUNNING.set(stack + (resolved,))
    try:
        yield Workflow.load(resolved)
    except WorkflowError as e:
        raise StepError(f"step {step_id!r}: {e}") from e
    finally:
        _RUNNING.reset(token)
