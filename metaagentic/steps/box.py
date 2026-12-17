"""Steps running a nested workflow: `BoxStep` (inline) and `WorkflowStep` (from a file)."""
from __future__ import annotations

import contextlib
import contextvars

from .. import events
from .base import Data, Step, StepError
from .registry import register_step

# Paths of the workflow files being run, outermost first, to detect reference cycles.
_running_workflow_files: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar(
    "running_workflow_files", default=())


def build_inline_workflow(step_description: str, workflow_data: dict):
    """Builds the workflow a step defines inline (`workflow_data`: its JSON object).
    `step_description` (e.g. "box step 'review'") starts the error message."""
    # Imported here: `workflow.py` itself imports the steps.
    from ..workflow import Workflow, WorkflowError
    try:
        return Workflow.from_dict(workflow_data)
    except (WorkflowError, StepError) as error:
        raise StepError(f"{step_description}: {error}") from error


@register_step
class BoxStep(Step):
    """Runs a workflow defined inline (`workflow`: a workflow JSON object with its own
    initial and final steps). The step's input is the input of the inner workflow, whose
    result is the step's output (it may set `transition`, like any step output)."""
    kind = "box"

    def __init__(self, id: str, workflow: dict):
        super().__init__(id)
        self.workflow = build_inline_workflow(f"box step {id!r}", workflow)

    def options(self) -> dict:
        return {"workflow": self.workflow.to_dict()}

    def run(self, input: Data, context: dict | None = None) -> Data:
        with events.scope(self.id):
            return self.workflow.run(input)


@register_step
class WorkflowStep(Step):
    """Runs another workflow, loaded from the JSON file `path`.

    `~` is expanded. A relative path is relative to the directory of the workflow file
    holding this step (the current directory if that workflow was not loaded from a file).
    A workflow that ends up running itself (a reference cycle) is an error."""
    kind = "workflow"

    def __init__(self, id: str, path: str):
        super().__init__(id)
        if not path:
            raise StepError(f"workflow step {id!r}: `path` must be non-empty")
        self.path = path

    def options(self) -> dict:
        return {"path": self.path}

    def run(self, input: Data, context: dict | None = None) -> Data:
        with load_workflow(self.id, self.path) as workflow:
            with events.scope(self.id):
                return workflow.run(input)


@contextlib.contextmanager
def load_workflow(step_id: str, path: str):
    """Loads the workflow file `path` for the step `step_id` and gives the workflow to the
    block. While the block runs the file counts as running: loading it again is a
    reference cycle, hence an error.

    Code the block runs in other threads must copy the context
    (`contextvars.copy_context`) inside the block."""
    # Imported here: `workflow.py` itself imports the steps.
    from ..workflow import Workflow, WorkflowError, resolve_path
    file_path = str(resolve_path(path))
    running_files = _running_workflow_files.get()
    if file_path in running_files:
        cycle = " -> ".join(running_files + (file_path,))
        raise StepError(f"step {step_id!r}: reference cycle {cycle}")
    token = _running_workflow_files.set(running_files + (file_path,))
    try:
        yield Workflow.load(file_path)
    except WorkflowError as error:
        raise StepError(f"step {step_id!r}: {error}") from error
    finally:
        _running_workflow_files.reset(token)
