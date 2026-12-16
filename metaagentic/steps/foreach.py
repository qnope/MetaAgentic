"""Step running a sub-workflow once per item of a list, in parallel: `ParallelForEachStep`."""
from __future__ import annotations

import contextvars
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from typing import Any

from .. import events
from .base import OUTPUT_KEY, Data, Step, StepError
from .box import load_workflow
from .registry import register_step
from . import condition, template

#: Key of the step's output: the output of each run, in the order of the list.
RESULTS_KEY = "results"
#: Runs at the same time when `max_parallel` is not given.
DEFAULT_MAX_PARALLEL = 4


@register_step
class ParallelForEachStep(Step):
    """Runs a sub-workflow once per element of a list, several at the same time.

    `items` is an expression over references, like a condition (`"plan.tasks"`,
    `"input.files"`), giving the list. The sub-workflow is defined inline (`workflow`, a
    workflow object, like a box) or loaded from a file (`path`, like a workflow step:
    relative to the directory of the workflow file holding this step); give one of them. Run `i` gets element `i` of the list as its input, with its own context: a
    dict as is (`{{input.title}}`), any other value under `output` (`{"output": element}`,
    so `{{input}}` renders it, like a workflow's plain-text input). At most `max_parallel` runs (default 4) go on at the same time.

    The output is `{"results": [output of each run]}`, in the order of the list (not the
    order they ended). When a run fails, no other run starts, the running ones are waited
    for, and the step fails with the error of each failed run."""
    kind = "parallel_for_each"

    def __init__(self, id: str, items: str, workflow: dict | None = None, path: str = "",
                 max_parallel: int = DEFAULT_MAX_PARALLEL):
        super().__init__(id)
        if not isinstance(items, str) or not items.strip():
            raise StepError(f"parallel_for_each step {id!r}: `items` must be an expression "
                            f"giving a list (e.g. \"plan.tasks\")")
        try:
            condition.parse(items)
        except StepError as e:
            raise StepError(f"parallel_for_each step {id!r}: `items`: {e}") from e
        if (workflow is None) == (not path):
            raise StepError(f"parallel_for_each step {id!r}: give the sub-workflow either "
                            f"inline (`workflow`) or as a file (`path`)")
        if isinstance(max_parallel, bool) or not isinstance(max_parallel, int) or max_parallel < 1:
            raise StepError(f"parallel_for_each step {id!r}: `max_parallel` must be an "
                            f"integer >= 1")
        self.items = items.strip()
        self.path = path
        self.max_parallel = max_parallel
        self.workflow = None
        if workflow is not None:
            from ..workflow import Workflow, WorkflowError  # circular import
            try:
                self.workflow = Workflow.from_dict(workflow)
            except (WorkflowError, StepError) as e:
                raise StepError(f"parallel_for_each step {id!r}: {e}") from e

    def options(self) -> dict:
        out: dict[str, Any] = {"items": self.items}
        if self.workflow is not None:
            out["workflow"] = self.workflow.to_dict()
        else:
            out["path"] = self.path
        if self.max_parallel != DEFAULT_MAX_PARALLEL:
            out["max_parallel"] = self.max_parallel
        return out

    def references(self) -> set[str]:
        return condition.references(self.items)

    def rename_reference(self, old: str, new: str) -> None:
        self.items = condition.rename(self.items, old, new)

    def run(self, input: Data, context: dict | None = None) -> Data:
        context = context or template.default_context(input)
        try:
            items = condition.value(self.items, context)
        except StepError as e:
            raise StepError(f"parallel_for_each step {self.id!r}: `items`: {e}") from e
        if not isinstance(items, list):
            raise StepError(f"parallel_for_each step {self.id!r}: `items` must give a list, "
                            f"got {type(items).__name__}")
        if self.workflow is not None:
            return self._run_all(self.workflow, items)
        with load_workflow(self.id, self.path) as workflow:
            return self._run_all(workflow, items)

    def _run_all(self, workflow, items: list) -> Data:
        if not items:
            return {RESULTS_KEY: []}
        with ThreadPoolExecutor(max_workers=min(self.max_parallel, len(items)),
                                thread_name_prefix=f"for-each-{self.id}") as pool:
            # Each run gets a copy of the current context (e.g. the workflow files running).
            # Run i reports its events under `<id>[i]/`.
            futures = [pool.submit(contextvars.copy_context().run, self._run_item, workflow,
                                   i, item)
                       for i, item in enumerate(items)]
            done, _ = wait(futures, return_when=FIRST_EXCEPTION)
            if any(f.exception() for f in done):
                for future in futures:
                    future.cancel()  # those not started yet
            wait(futures)
        errors = [f"item {i}: {f.exception()}" for i, f in enumerate(futures)
                  if not f.cancelled() and f.exception()]
        if errors:
            raise StepError(f"parallel_for_each step {self.id!r}: "
                            f"{len(errors)} of {len(items)} runs failed:\n" + "\n".join(errors))
        return {RESULTS_KEY: [f.result() for f in futures]}

    def _run_item(self, workflow, index: int, item: Any) -> Data:
        with events.scope(f"{self.id}[{index}]"):
            return workflow.run(item_input(item))


def item_input(item: Any) -> Data:
    """Input of the run for `item`: a dict as is, any other value as `{"output": item}`."""
    return dict(item) if isinstance(item, dict) else {OUTPUT_KEY: item}
