"""Step running a sub-workflow once per element of a list, in parallel."""
from __future__ import annotations

import contextvars
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait
from typing import Any

from .. import events
from .base import OUTPUT_KEY, Data, Step, StepError
from .box import build_inline_workflow, load_workflow
from .registry import register_step
from . import condition, template

# Key of the step's output: the output of each run, in the order of the list.
RESULTS_KEY = "results"
# How many runs go on at the same time when `max_parallel` is not given.
DEFAULT_MAX_PARALLEL = 4


@register_step
class ParallelForEachStep(Step):
    """Runs a sub-workflow once per element of a list, several at the same time.

    - `items`: an expression giving the list, written like a condition (`"plan.tasks"`,
      `"input.files"`).
    - The sub-workflow is given either inline (`workflow`, a workflow object, like a box)
      or as a file (`path`, like a workflow step). Exactly one of the two.
    - `max_parallel`: how many runs go on at the same time at most (default 4).

    Run number `i` gets element `i` of the list as its input (see `item_input`) and has
    its own context.

    The output is `{"results": [output of each run]}`, in the order of the list (not in the
    order the runs ended). When a run fails, no other run starts, the running ones are
    waited for, and the step fails with the error of each failed run."""
    kind = "parallel_for_each"

    def __init__(self, id: str, items: str, workflow: dict | None = None, path: str = "",
                 max_parallel: int = DEFAULT_MAX_PARALLEL):
        super().__init__(id)
        step_description = f"parallel_for_each step {id!r}"
        if not isinstance(items, str) or not items.strip():
            raise StepError(f"{step_description}: `items` must be an expression "
                            f"giving a list (e.g. \"plan.tasks\")")
        try:
            condition.parse(items)
        except StepError as error:
            raise StepError(f"{step_description}: `items`: {error}") from error
        has_inline_workflow = workflow is not None
        has_workflow_file = bool(path)
        if has_inline_workflow == has_workflow_file:
            raise StepError(f"{step_description}: give the sub-workflow either "
                            f"inline (`workflow`) or as a file (`path`)")
        is_integer = isinstance(max_parallel, int) and not isinstance(max_parallel, bool)
        if not is_integer or max_parallel < 1:
            raise StepError(f"{step_description}: `max_parallel` must be an integer >= 1")
        self.items = items.strip()
        self.path = path
        self.max_parallel = max_parallel
        self.workflow = None
        if has_inline_workflow:
            self.workflow = build_inline_workflow(step_description, workflow)

    def options(self) -> dict:
        fields: dict[str, Any] = {"items": self.items}
        if self.workflow is not None:
            fields["workflow"] = self.workflow.to_dict()
        else:
            fields["path"] = self.path
        if self.max_parallel != DEFAULT_MAX_PARALLEL:
            fields["max_parallel"] = self.max_parallel
        return fields

    def references(self) -> set[str]:
        return condition.references(self.items)

    def rename_reference(self, old: str, new: str) -> None:
        self.items = condition.rename(self.items, old, new)

    def run(self, input: Data, context: dict | None = None) -> Data:
        context = context or template.default_context(input)
        try:
            items = condition.value(self.items, context)
        except StepError as error:
            raise StepError(
                f"parallel_for_each step {self.id!r}: `items`: {error}") from error
        if not isinstance(items, list):
            raise StepError(f"parallel_for_each step {self.id!r}: `items` must give a list, "
                            f"got {type(items).__name__}")
        if self.workflow is not None:
            return self._run_for_each_item(self.workflow, items)
        with load_workflow(self.id, self.path) as workflow:
            return self._run_for_each_item(workflow, items)

    def _run_for_each_item(self, workflow, items: list) -> Data:
        if not items:
            return {RESULTS_KEY: []}
        number_of_threads = min(self.max_parallel, len(items))
        with ThreadPoolExecutor(max_workers=number_of_threads,
                                thread_name_prefix=f"for-each-{self.id}") as thread_pool:
            runs: list[Future] = []
            for index, item in enumerate(items):
                # Each thread gets a copy of the current context variables (the listener
                # of run events, the workflow files being run...).
                context_of_the_run = contextvars.copy_context()
                runs.append(thread_pool.submit(
                    context_of_the_run.run, self._run_one_item, workflow, index, item))
            ended_runs, _ = wait(runs, return_when=FIRST_EXCEPTION)
            if any(run.exception() for run in ended_runs):
                for run in runs:
                    run.cancel()  # only cancels the runs that have not started yet
            wait(runs)
        errors = [f"item {index}: {run.exception()}" for index, run in enumerate(runs)
                  if not run.cancelled() and run.exception()]
        if errors:
            raise StepError(
                f"parallel_for_each step {self.id!r}: "
                f"{len(errors)} of {len(items)} runs failed:\n" + "\n".join(errors))
        return {RESULTS_KEY: [run.result() for run in runs]}

    def _run_one_item(self, workflow, index: int, item: Any) -> Data:
        """Runs the sub-workflow for one element. Its events are reported under
        `<step id>[<index>]/`."""
        with events.scope(f"{self.id}[{index}]"):
            return workflow.run(item_input(item))


def item_input(item: Any) -> Data:
    """The input of the run for `item`: a dict as it is (`{{input.title}}` reads its
    keys), any other value as `{"output": item}` (`{{input}}` renders it)."""
    if isinstance(item, dict):
        return dict(item)
    return {OUTPUT_KEY: item}
