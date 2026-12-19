"""Workflow: steps connected by transitions."""
from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path
from typing import Callable, Iterable

from . import events, replay
from .clients.usage import measure
from .steps import DEBUG_KEY, OUTPUT_KEY, Data, FinalStep, Step, create_step
from .steps import condition
from .steps.template import HISTORY_REF, INPUT_REF, PREVIOUS_REF, RESERVED
from .workflow_error import WorkflowError
from .workflow_paths import base_directory, resolve_path
from .workflow_transitions import choose_transition
from .workflow_validation import validate_workflow

__all__ = ["Workflow", "WorkflowError", "descend", "move_step", "resolve_path"]

DEFAULT_MAX_STEPS = 1000
WORKFLOW_FIELDS = {"name", "max_steps", "steps", "transitions"}
FIELDS_WITH_THEIR_OWN_OPERATION = {"id", "kind", "transitions"}


class Workflow:
    """Starts at the single `InitialStep`, follows the transition each step emits and ends
    on a `FinalStep`, whose input is the result. Loops are allowed; `max_steps` bounds them.

    A step only declares the transition labels it can emit. The workflow says where each
    one leads: `wiring[step id][label]` is the id of the target step.
    """

    def __init__(self, steps: Iterable[Step], wiring: dict[str, dict[str, str]],
                 name: str = "", max_steps: int = DEFAULT_MAX_STEPS):
        self.name = name
        self.max_steps = max_steps
        # Absolute path of the file the workflow was loaded from (set by `load`), else None.
        self.source: Path | None = None
        self.steps: dict[str, Step] = {}
        for step in steps:
            if step.id in self.steps:
                raise WorkflowError(f"duplicate step id {step.id!r}")
            self.steps[step.id] = step
        self.wiring = {step_id: dict(targets_by_label)
                       for step_id, targets_by_label in wiring.items()}
        self._validate()

    def _validate(self) -> None:
        self.initial = validate_workflow(self.steps, self.wiring)

    # ---- Editing. Every edit must leave the workflow valid: otherwise the workflow is
    # ---- left unchanged and an error is raised.

    def add_step(self, step: Step, wiring: dict[str, str] | None = None) -> None:
        """Adds a step with its outgoing transitions `wiring` ({label: target step id}).
        When the step declares no label, the labels of `wiring` become its declared ones."""
        if step.id in self.steps:
            raise WorkflowError(f"duplicate step id {step.id!r}")
        targets_by_label = dict(wiring or {})
        with self._undo_changes_if_invalid():
            if not step.transitions:
                step.transitions = list(targets_by_label)
            self.steps[step.id] = step
            if targets_by_label:
                self.wiring[step.id] = targets_by_label

    def update_step(self, step_id: str, fields: dict) -> None:
        """Changes fields of a step that are specific to its kind (not `id`, `kind` nor
        `transitions`, which have their own operations)."""
        current_fields = self._step(step_id).to_dict()
        self._replace_step(step_id, current_fields, fields)

    def change_step_kind(self, step_id: str, kind: str, fields: dict | None = None) -> None:
        """Replaces a step by one of another `kind` (with the `fields` of that kind),
        keeping its id, its declared transitions and its wiring."""
        declared_labels = list(self._step(step_id).transitions)
        kept_fields = {"kind": kind, "id": step_id, "transitions": declared_labels}
        self._replace_step(step_id, kept_fields, fields or {})

    def _replace_step(self, step_id: str, current_fields: dict, new_fields: dict) -> None:
        forbidden_fields = set(new_fields) & FIELDS_WITH_THEIR_OWN_OPERATION
        if forbidden_fields:
            raise WorkflowError(
                f"cannot update {sorted(forbidden_fields)} of step {step_id!r}")
        all_fields = dict(current_fields)
        all_fields.update(new_fields)
        new_step = create_step(all_fields)
        with self._undo_changes_if_invalid():
            self.steps[step_id] = new_step

    def add_transition(self, step_id: str, label: str, target: str) -> None:
        """Declares the transition `label` on `step_id` and makes it lead to `target`."""
        step = self._step(step_id)
        self._step(target)
        if label in self.wiring.get(step_id, {}):
            raise WorkflowError(f"step {step_id!r} already has a transition {label!r}")
        with self._undo_changes_if_invalid():
            if label not in step.transitions:
                step.transitions.append(label)
            self.wiring.setdefault(step_id, {})[label] = target

    def remove_transition(self, step_id: str, label: str) -> None:
        """Removes the transition `label` of `step_id`: its target and its declaration."""
        self._wired_transitions(step_id, label)
        with self._undo_changes_if_invalid():
            self._drop_transition(step_id, label)

    def retarget_transition(self, step_id: str, label: str, target: str) -> None:
        """Makes the transition `label` of `step_id` lead to another step."""
        targets_by_label = self._wired_transitions(step_id, label)
        self._step(target)
        with self._undo_changes_if_invalid():
            targets_by_label[label] = target

    def set_condition(self, step_id: str, label: str, expression: str | None) -> None:
        """Sets the condition of the transition `label` of `step_id`. With None or an empty
        expression the condition is removed: the label becomes a fallback."""
        step = self._step(step_id)
        if label not in step.transitions:
            raise WorkflowError(f"step {step_id!r} has no transition {label!r}")
        if not expression or not expression.strip():
            step.conditions.pop(label, None)
            return
        condition.parse(expression)
        with self._undo_changes_if_invalid():
            step.conditions[label] = expression.strip()

    def rename_step(self, step_id: str, new_id: str) -> None:
        """Changes the id of a step, in the transitions leaving it, in those leading to it
        and in the references of the other steps."""
        step = self._step(step_id)
        if not new_id:
            raise WorkflowError("new step id must be non-empty")
        if new_id == step_id:
            return
        if new_id in self.steps:
            raise WorkflowError(f"duplicate step id {new_id!r}")
        if new_id in RESERVED:
            raise WorkflowError(f"{new_id!r} is reserved (references), not a valid step id")

        def renamed(some_step_id: str) -> str:
            return new_id if some_step_id == step_id else some_step_id

        step.id = new_id
        for other_step in self.steps.values():
            other_step.rename_reference(step_id, new_id)
            other_step.conditions = {
                label: condition.rename(expression, step_id, new_id)
                for label, expression in other_step.conditions.items()}
        self.steps = {renamed(some_step_id): some_step
                      for some_step_id, some_step in self.steps.items()}
        new_wiring = {}
        for source_step_id, targets_by_label in self.wiring.items():
            new_wiring[renamed(source_step_id)] = {
                label: renamed(target_step_id)
                for label, target_step_id in targets_by_label.items()}
        self.wiring = new_wiring
        self.initial = renamed(self.initial)

    def remove_step(self, step_id: str) -> None:
        """Removes a step, the transitions leaving it and those leading to it (which are
        also removed from the labels their source step declares)."""
        self._step(step_id)
        with self._undo_changes_if_invalid():
            for source_step_id, label in self.transitions_leading_to(step_id):
                self._drop_transition(source_step_id, label)
            self.wiring.pop(step_id, None)
            del self.steps[step_id]

    def transitions_leading_to(self, step_id: str) -> list[tuple[str, str]]:
        """The (source step id, label) of each transition another step has to `step_id`."""
        transitions = []
        for source_step_id, targets_by_label in self.wiring.items():
            for label, target_step_id in targets_by_label.items():
                if target_step_id == step_id and source_step_id != step_id:
                    transitions.append((source_step_id, label))
        return transitions

    def _step(self, step_id: str) -> Step:
        if step_id not in self.steps:
            raise WorkflowError(f"unknown step {step_id!r}")
        return self.steps[step_id]

    def _wired_transitions(self, step_id: str, label: str) -> dict[str, str]:
        """The {label: target step id} of `step_id`, which must hold `label`."""
        self._step(step_id)
        targets_by_label = self.wiring.get(step_id, {})
        if label not in targets_by_label:
            raise WorkflowError(f"step {step_id!r} has no wired transition {label!r}")
        return targets_by_label

    def _drop_transition(self, step_id: str, label: str) -> None:
        step = self.steps[step_id]
        del self.wiring[step_id][label]
        if not self.wiring[step_id]:
            del self.wiring[step_id]
        if label in step.transitions:
            step.transitions.remove(label)
        step.conditions.pop(label, None)

    @contextlib.contextmanager
    def _undo_changes_if_invalid(self):
        """Validates the workflow after the changes made inside the block. When a change
        or the validation fails, puts the workflow back as it was and raises the error."""
        saved_steps = dict(self.steps)
        saved_wiring = {step_id: dict(targets_by_label)
                        for step_id, targets_by_label in self.wiring.items()}
        saved_labels = {step_id: list(step.transitions)
                        for step_id, step in self.steps.items()}
        saved_conditions = {step_id: dict(step.conditions)
                            for step_id, step in self.steps.items()}
        try:
            yield
            self._validate()
        except Exception:
            self.steps = saved_steps
            self.wiring = saved_wiring
            for step_id, step in saved_steps.items():
                step.transitions[:] = saved_labels[step_id]
                step.conditions = saved_conditions[step_id]
            raise

    # ---- Running

    def resolve_transition(self, step: Step, output: Data,
                           context: dict | None = None) -> tuple[str, Data]:
        """Returns (label emitted by `step`, data to pass on without the reserved key
        `transition`). See `choose_transition`."""
        return choose_transition(step, output, context)

    def run(self, input: Data | str | None = None,
            on_event: Callable[[str, str, str | None, str | None], None] | None = None) -> Data:
        """Runs the workflow and returns the data its final step received.

        A plain-text input becomes `{"output": text}`, so `{{input}}` renders that text.

        `on_event(event, step_id, label, target)` is called while it runs with the event:
        - "enter" before a step runs;
        - "reused" instead of running the step, when the run resumes a failed run and the
          step had given an output in it (`replay.py`), followed by "output";
        - "output" with the data the step returned as `target`;
        - "debug" when that data holds a `debug` value (given as `target`);
        - "metrics" with what the step cost as `target`: `{"seconds": ..., "usage": {...}}`
          (`usage`: the tokens of its harness calls, sub-workflows included, when the
          harness tells them; see `clients/usage.py`), also reported for a step
          that fails (without "output"): its tokens were spent too;
        - "transition" once the step emitted `label`, leading to step `target`.
        Without `on_event`, a nested run reports to the listener of the run it is nested in
        (see `events.py`).

        Each step gets a context, which its `{{...}}` references read: `input` (the
        workflow's input), `previous` (the step's own input), under each step id the latest
        data that step passed on and, under `history`, the list of all the data each step
        passed on, oldest first. A nested workflow (box) has its own context.

        While it runs, relative sub-workflow paths are relative to the directory of the
        file the workflow was loaded from, if any."""
        directory_of_file = self.source.parent if self.source else None
        with base_directory(directory_of_file):
            with events.sink(on_event or events.current()) as event_listener:
                return self._run(input, event_listener)

    def _run(self, input: Data | str | None, event_listener) -> Data:
        def report(event: str, step_id: str, label: str | None, target) -> None:
            if event_listener:
                event_listener(event, step_id, label, target)

        if isinstance(input, str):
            data: Data = {OUTPUT_KEY: input}
        else:
            data = dict(input or {})
        history: dict[str, list[Data]] = {step_id: [] for step_id in self.steps}
        context: dict = {INPUT_REF: data, HISTORY_REF: history}
        current_step_id = self.initial
        for _ in range(self.max_steps):
            step = self.steps[current_step_id]
            report("enter", step.id, None, None)
            context[PREVIOUS_REF] = data
            was_recorded, recorded_output = replay.recorded_output(step.id)
            if was_recorded:
                report(replay.REUSED_EVENT, step.id, None, None)
                data = recorded_output
                report("output", step.id, None, data)
            else:
                data, metrics = _run_and_measure(step, data, context, report)
                report("output", step.id, None, data)
                report("metrics", step.id, None, metrics)
            if isinstance(data, dict) and data.get(DEBUG_KEY):
                report("debug", step.id, None, data[DEBUG_KEY])
            if isinstance(step, FinalStep):
                return data
            label, data = self.resolve_transition(step, data, context)
            context[step.id] = data
            history[step.id].append(data)
            current_step_id = self.wiring[step.id][label]
            report("transition", step.id, label, current_step_id)
        raise WorkflowError(f"exceeded max_steps={self.max_steps} (infinite loop?)")

    # ---- Reading and writing JSON

    @classmethod
    def from_dict(cls, data: dict) -> "Workflow":
        """Builds a workflow from its JSON object:
        {"name", "max_steps", "steps": [{"kind", "id", "transitions": [labels], ...}],
        "transitions": {step id: {label: target step id}}}."""
        if not isinstance(data, dict):
            raise WorkflowError("workflow must be a JSON object")
        unknown_fields = set(data) - WORKFLOW_FIELDS
        if unknown_fields:
            raise WorkflowError(f"unknown workflow fields {sorted(unknown_fields)}")
        if "steps" not in data:
            raise WorkflowError("workflow has no `steps`")
        steps = [create_step(step_data) for step_data in data["steps"]]
        wiring = data.get("transitions", {})
        if not _is_valid_wiring(wiring):
            raise WorkflowError("`transitions` must map step ids to {label: target step id}")
        return cls(steps, wiring, data.get("name", ""),
                   data.get("max_steps", DEFAULT_MAX_STEPS))

    def to_dict(self) -> dict:
        """The JSON object of the workflow (the inverse of `from_dict`)."""
        return {
            "name": self.name,
            "max_steps": self.max_steps,
            "steps": [step.to_dict() for step in self.steps.values()],
            "transitions": {step_id: dict(targets_by_label)
                            for step_id, targets_by_label in self.wiring.items()},
        }

    @classmethod
    def from_json(cls, text: str) -> "Workflow":
        return cls.from_dict(json.loads(text))

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    def save(self, path: str | os.PathLike) -> None:
        Path(path).write_text(self.to_json() + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | os.PathLike) -> "Workflow":
        """Loads a workflow file. The workflow remembers the file (`source`): the relative
        sub-workflow paths of its steps are relative to that file's directory."""
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as error:
            raise WorkflowError(
                f"cannot read workflow file {str(path)!r}: {error}") from error
        try:
            workflow = cls.from_json(text)
        except json.JSONDecodeError as error:
            raise WorkflowError(f"{str(path)!r} is not valid JSON: {error}") from error
        workflow.source = Path(path).resolve()
        return workflow


def _is_valid_wiring(wiring) -> bool:
    """Whether `wiring` has the shape {step id: {label: target step id}}."""
    if not isinstance(wiring, dict):
        return False
    for targets_by_label in wiring.values():
        if not isinstance(targets_by_label, dict):
            return False
        for target_step_id in targets_by_label.values():
            if not isinstance(target_step_id, str):
                return False
    return True


def descend(workflow: Workflow, path: list) -> Workflow:
    """The workflow nested inside the chain of box step ids `path` (empty: `workflow`
    itself). A `parallel_for_each` step with an inline sub-workflow counts as a box."""
    for box_step_id in path:
        box_step = workflow.steps.get(box_step_id)
        inner_workflow = getattr(box_step, "workflow", None)
        if not isinstance(inner_workflow, Workflow):
            raise WorkflowError(f"{box_step_id!r} is not a box step")
        workflow = inner_workflow
    return workflow


def move_step(workflow: Workflow, src_path: list, dest_path: list, step_id: str,
              new_id: str | None = None) -> None:
    """Moves a step to another level (into or out of a box).

    Its transitions are dropped, since they led to steps of the old level. The steps that
    led to it now lead to its successor. In the new level it leads to the final step."""
    source_workflow = descend(workflow, src_path)
    destination_workflow = descend(workflow, dest_path)
    step = source_workflow._step(step_id)
    if step.kind in ("initial", "final"):
        raise WorkflowError("initial and final steps cannot be moved to another level")
    path_of_the_step_itself = src_path + [step_id]
    if dest_path[:len(path_of_the_step_itself)] == path_of_the_step_itself:
        raise WorkflowError("a box cannot be moved into itself")
    new_id = new_id or step_id
    if new_id in destination_workflow.steps:
        raise WorkflowError(f"duplicate step id {new_id!r}")

    successor_step_id = _first_other_target(source_workflow, step_id)
    if successor_step_id is not None:
        for source_step_id, label in source_workflow.transitions_leading_to(step_id):
            source_workflow.retarget_transition(source_step_id, label, successor_step_id)
    source_workflow.remove_step(step_id)

    step.id = new_id
    labels = list(step.transitions) or ["next"]
    step.transitions = []
    final_step_id = _first_final_step_id(destination_workflow)
    destination_workflow.add_step(step, {label: final_step_id for label in labels})


def _first_other_target(workflow: Workflow, step_id: str) -> str | None:
    """The first step `step_id` leads to, other than itself (None if there is none)."""
    for target_step_id in workflow.wiring.get(step_id, {}).values():
        if target_step_id != step_id:
            return target_step_id
    return None


def _first_final_step_id(workflow: Workflow) -> str:
    for step in workflow.steps.values():
        if step.kind == "final":
            return step.id
    raise WorkflowError("no final step")


def _run_and_measure(step: Step, data: Data, context: dict, report) -> tuple[Data, dict]:
    """Runs `step`; returns its output and what it cost: `{"seconds", "usage"}`, `usage`
    only when its harness calls told some.

    When the step fails (or the run is interrupted), what it cost until then is reported
    as its "metrics" event before the error goes on: its tokens were spent too, and the
    total of the run must count them."""
    start = time.monotonic()
    with measure() as meter:
        try:
            output = step.run(data, context)
        except BaseException:
            report("metrics", step.id, None, _metrics_since(start, meter))
            raise
    return output, _metrics_since(start, meter)


def _metrics_since(start: float, meter) -> dict:
    """What a step cost: the time since `start` and the usage `meter` added up."""
    metrics: dict = {"seconds": round(time.monotonic() - start, 3)}
    if not meter.usage.is_empty():
        metrics["usage"] = meter.usage.to_dict()
    return metrics
