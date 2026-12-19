"""Step running a sub-workflow once per element of a list, in parallel."""
from __future__ import annotations

import contextlib
import contextvars
import queue
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait
from typing import Any

from .. import events, worktrees
from ..working_directory import working_directory, working_directory_path
from .base import OUTPUT_KEY, Data, Step, StepError
from .box import build_inline_workflow, load_workflow
from .registry import register_step
from . import condition, template

# Key of the step's output: the output of each run, in the order of the list.
RESULTS_KEY = "results"
# Key of the step's output with `worktree`: the worktree each run worked in, in list order.
WORKTREES_KEY = "worktrees"
# How many runs go on at the same time when `max_parallel` is not given.
DEFAULT_MAX_PARALLEL = 4
# `worktree` value giving each run a new git worktree.
NEW_WORKTREE = "new"


@register_step
class ParallelForEachStep(Step):
    """Runs a sub-workflow once per element of a list, several at the same time.

    - `items`: an expression giving the list, written like a condition (`"plan.tasks"`,
      `"input.files"`).
    - The sub-workflow is given either inline (`workflow`, a workflow object, like a box)
      or as a file (`path`, like a workflow step). Exactly one of the two.
    - `max_parallel`: how many runs go on at the same time at most (default 4).
    - `worktree` (optional): where the runs work (`worktrees.py`). Without it, all in the
      working directory of the workflow. `"new"`: each run in a new git worktree of the
      repository of that directory, on a new branch, kept afterwards (to merge the work).
      A list of worktree names (folder or branch: `["../app-a", "app-b"]`): a pool of
      worktrees, each run takes one that no other run uses, so worktrees the user already
      set up (builds configured) are reused; a name naming none creates it. At most as many
      runs go on at the same time as the pool has worktrees.

    Run number `i` gets element `i` of the list as its input (see `item_input`) and has
    its own context.

    The output is `{"results": [output of each run]}`, in the order of the list (not in the
    order the runs ended). When a run fails, no other run starts, the running ones are
    waited for, and the step fails with the error of each failed run. With `worktree`, the
    output also has `"worktrees"`: the worktree (`path`, `branch`) of each run."""
    kind = "parallel_for_each"

    def __init__(self, id: str, items: str, workflow: dict | None = None, path: str = "",
                 max_parallel: int = DEFAULT_MAX_PARALLEL,
                 worktree: str | list[str] | None = None):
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
        self.worktree = _checked_worktree(step_description, worktree)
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
        if self.worktree is not None:
            fields["worktree"] = self.worktree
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
            return {RESULTS_KEY: []} if self.worktree is None else {
                RESULTS_KEY: [], WORKTREES_KEY: []}
        places = _RunPlaces(self.id, self.worktree)
        number_of_threads = min(self.max_parallel, len(items), places.capacity)
        with ThreadPoolExecutor(max_workers=number_of_threads,
                                thread_name_prefix=f"for-each-{self.id}") as thread_pool:
            runs: list[Future] = []
            for index, item in enumerate(items):
                # Each thread gets a copy of the current context variables (the listener
                # of run events, the workflow files being run...).
                context_of_the_run = contextvars.copy_context()
                runs.append(thread_pool.submit(
                    context_of_the_run.run, self._run_one_item, workflow, index, item,
                    places))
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
        outputs_and_worktrees = [run.result() for run in runs]
        output: Data = {RESULTS_KEY: [run_output for run_output, _ in outputs_and_worktrees]}
        if self.worktree is not None:
            output[WORKTREES_KEY] = [worktree for _, worktree in outputs_and_worktrees]
        return output

    def _run_one_item(self, workflow, index: int, item: Any,
                      places: "_RunPlaces") -> tuple[Data, dict | None]:
        """Runs the sub-workflow for one element, in its worktree if the step has
        `worktree`. Its events are reported under `<step id>[<index>]/`. Returns (its
        output, its worktree `{path, branch}` or None)."""
        with events.scope(f"{self.id}[{index}]"):
            with places.place_for(index) as worktree:
                return workflow.run(item_input(item)), worktree


class _RunPlaces:
    """Where the runs of a parallel_for_each work: in the working directory of the
    workflow, in a new worktree each (`"new"`), or in a worktree of a pool."""

    def __init__(self, step_id: str, worktree_setting: str | list[str] | None):
        self.step_id = step_id
        self.setting = worktree_setting
        # The directory of the workflow, read in the thread running the step: the runs,
        # in other threads, start their worktrees from its repository.
        self.directory = working_directory_path()
        self.pool: queue.Queue | None = None
        if isinstance(worktree_setting, list):
            self.pool = queue.Queue()
            for name in worktree_setting:
                self.pool.put(name)

    @property
    def capacity(self) -> float:
        """How many runs can go on at the same time: the size of the pool, if any."""
        if self.pool is None:
            return float("inf")
        return len(self.setting)

    @contextlib.contextmanager
    def place_for(self, index: int):
        """Inside the block, the run number `index` works in its place; gives its worktree
        (`{path, branch}`) or None."""
        if self.setting is None:
            yield None
            return
        if self.pool is None:
            worktree = self._new_worktree(index)
            with working_directory(worktrees.same_place_in(worktree, self.directory)):
                yield _worktree_summary(worktree)
            return
        name = self.pool.get()
        try:
            worktree = self._pool_worktree(name)
            with working_directory(worktrees.same_place_in(worktree, self.directory)):
                yield _worktree_summary(worktree)
        finally:
            self.pool.put(name)

    def _new_worktree(self, index: int) -> worktrees.Worktree:
        try:
            return worktrees.create_new_worktree(self.directory, f"{self.step_id}-{index}")
        except worktrees.WorktreeError as error:
            raise StepError(f"worktree: {error}") from error

    def _pool_worktree(self, name: str) -> worktrees.Worktree:
        try:
            worktree, _ = worktrees.use_worktree(self.directory, name)
        except worktrees.WorktreeError as error:
            raise StepError(f"worktree {name!r}: {error}") from error
        return worktree


def _worktree_summary(worktree: worktrees.Worktree) -> dict:
    return {"path": worktree.path, "branch": worktree.branch}


def _checked_worktree(step_description: str, worktree) -> str | list[str] | None:
    """The `worktree` setting of the step, refused unless None, "new" or a non-empty list
    of names without duplicates."""
    if worktree is None or worktree == NEW_WORKTREE:
        return worktree
    is_list_of_names = (isinstance(worktree, list) and worktree
                        and all(isinstance(name, str) and name.strip() for name in worktree))
    if not is_list_of_names:
        raise StepError(f"{step_description}: `worktree` must be \"{NEW_WORKTREE}\" or a "
                        f"non-empty list of worktree names (folder or branch)")
    names = [name.strip() for name in worktree]
    if len(set(names)) != len(names):
        raise StepError(f"{step_description}: `worktree` names the same worktree twice")
    return names


def item_input(item: Any) -> Data:
    """The input of the run for `item`: a dict as it is (`{{input.title}}` reads its
    keys), any other value as `{"output": item}` (`{{input}}` renders it)."""
    if isinstance(item, dict):
        return dict(item)
    return {OUTPUT_KEY: item}
