"""Workflow: steps connected by transitions."""
from __future__ import annotations

import contextvars
import json
import os
from pathlib import Path
from typing import Callable, Iterable

from . import events
from .steps import DEBUG_KEY, OUTPUT_KEY, TRANSITION_KEY, Data, FinalStep, InitialStep, Step, StepError, create_step
from .steps import condition
from .steps.template import HISTORY_REF, INPUT_REF, PREVIOUS_REF, RESERVED


def _references(step: Step) -> set[str]:
    """Names referenced by a step: its texts (prompts) and its transition conditions."""
    refs = set(step.references())
    for expression in step.conditions.values():
        refs |= condition.references(expression)
    return refs


class WorkflowError(ValueError):
    """Raised when a workflow is invalid or fails at run time."""


#: Directory of the workflow file being run (None: not run from a file). Nested workflows
#: defined inline (boxes, inline `parallel_for_each`) keep the directory of their file.
_BASE_DIR: contextvars.ContextVar[Path | None] = contextvars.ContextVar("_base_dir", default=None)


def resolve_path(path: str | os.PathLike) -> Path:
    """Absolute path of a sub-workflow file named in a workflow (`WorkflowStep`,
    `parallel_for_each`): `~` is expanded, an absolute path is kept, a relative path is
    relative to the directory of the workflow file being run (else to the current
    directory)."""
    p = Path(os.path.expanduser(os.fspath(path)))
    if not p.is_absolute():
        p = (_BASE_DIR.get() or Path.cwd()) / p
    return p.resolve()


class Workflow:
    """Starts at the single `InitialStep`, follows the transitions emitted by each step,
    ends on a `FinalStep` whose input is the result. Cycles are allowed (loops);
    `max_steps` bounds them.

    A step only declares the transition labels it can emit; the workflow wires them:
    `wiring[step_id][label] = target step id`.
    """

    def __init__(self, steps: Iterable[Step], wiring: dict[str, dict[str, str]],
                 name: str = "", max_steps: int = 1000):
        self.name = name
        self.max_steps = max_steps
        #: Absolute path of the file it was loaded from (`load`), else None: relative
        #: sub-workflow paths of its steps are relative to that file's directory.
        self.source: Path | None = None
        self.steps: dict[str, Step] = {}
        for step in steps:
            if step.id in self.steps:
                raise WorkflowError(f"duplicate step id {step.id!r}")
            self.steps[step.id] = step
        self.wiring = {sid: dict(labels) for sid, labels in wiring.items()}
        self._validate()

    def _validate(self) -> None:
        initials = [s.id for s in self.steps.values() if isinstance(s, InitialStep)]
        finals = [s.id for s in self.steps.values() if isinstance(s, FinalStep)]
        if len(initials) != 1:
            raise WorkflowError(f"expected exactly one initial step, found {len(initials)}")
        if not finals:
            raise WorkflowError("no final step")
        self.initial = initials[0]
        for step in self.steps.values():
            if step.id in RESERVED:
                raise WorkflowError(f"{step.id!r} is reserved (references), not a valid step id")
            unknown = sorted(_references(step) - RESERVED - set(self.steps))
            if unknown:
                raise WorkflowError(f"step {step.id!r} references unknown step {unknown[0]!r}")
        for sid in self.wiring:
            if sid not in self.steps:
                raise WorkflowError(f"transitions given for unknown step {sid!r}")
        for step in self.steps.values():
            wired = self.wiring.get(step.id, {})
            if isinstance(step, FinalStep):
                if step.transitions or wired:
                    raise WorkflowError(f"final step {step.id!r} cannot have transitions")
                continue
            if not step.transitions:
                raise WorkflowError(f"step {step.id!r} declares no transition")
            undeclared = sorted(set(step.conditions) - set(step.transitions))
            if undeclared:
                raise WorkflowError(
                    f"step {step.id!r}: condition for undeclared label {undeclared[0]!r}")
            if set(wired) != set(step.transitions):
                raise WorkflowError(
                    f"step {step.id!r}: wired transitions {sorted(wired)} "
                    f"do not match its declared ones {sorted(step.transitions)}")
            for label, target in wired.items():
                if target not in self.steps:
                    raise WorkflowError(
                        f"step {step.id!r}, transition {label!r}: unknown step {target!r}")
                if target == self.initial:
                    raise WorkflowError(
                        f"step {step.id!r}, transition {label!r}: "
                        f"initial step {target!r} cannot have incoming transitions")
        reachable, todo = set(), [self.initial]
        while todo:
            sid = todo.pop()
            if sid not in reachable:
                reachable.add(sid)
                todo += self.wiring.get(sid, {}).values()
        if not reachable & set(finals):
            raise WorkflowError("no final step is reachable from the initial step")

    def add_step(self, step: Step, wiring: dict[str, str] | None = None) -> None:
        """Adds a step with its outgoing transitions `wiring` ({label: target id}, which also
        become the step's declared labels when it declares none). The workflow must stay
        valid, otherwise it is left unchanged and an error is raised."""
        if step.id in self.steps:
            raise WorkflowError(f"duplicate step id {step.id!r}")
        wiring = dict(wiring or {})

        def apply() -> None:
            if not step.transitions:
                step.transitions = list(wiring)
            self.steps[step.id] = step
            if wiring:
                self.wiring[step.id] = wiring
        self._mutate(apply)

    def update_step(self, step_id: str, fields: dict) -> None:
        """Changes kind-specific fields of a step (not `id`, `kind` nor `transitions`, which
        have their own operations). The workflow must stay valid, otherwise it is left
        unchanged and an error is raised."""
        self._replace_step(step_id, self._step(step_id).to_dict(), fields)

    def change_step_kind(self, step_id: str, kind: str, fields: dict | None = None) -> None:
        """Replaces a step by one of another `kind` (with its kind-specific `fields`), keeping
        its id, declared transitions and wiring. The workflow must stay valid, otherwise it is
        left unchanged and an error is raised."""
        base = {"kind": kind, "id": step_id, "transitions": list(self._step(step_id).transitions)}
        self._replace_step(step_id, base, fields or {})

    def _replace_step(self, step_id: str, base: dict, fields: dict) -> None:
        forbidden = set(fields) & {"id", "kind", "transitions"}
        if forbidden:
            raise WorkflowError(f"cannot update {sorted(forbidden)} of step {step_id!r}")
        new = create_step({**base, **fields})
        self._mutate(lambda: self.steps.__setitem__(step_id, new))

    def add_transition(self, step_id: str, label: str, target: str) -> None:
        """Declares the transition `label` on `step_id` and wires it to `target`. The
        workflow must stay valid, otherwise it is left unchanged and an error is raised."""
        step = self._step(step_id)
        self._step(target)
        if label in self.wiring.get(step_id, {}):
            raise WorkflowError(f"step {step_id!r} already has a transition {label!r}")

        def apply() -> None:
            if label not in step.transitions:
                step.transitions.append(label)
            self.wiring.setdefault(step_id, {})[label] = target
        self._mutate(apply)

    def remove_transition(self, step_id: str, label: str) -> None:
        """Removes the transition `label` of `step_id` (its wiring and its declaration).
        The workflow must stay valid, otherwise it is left unchanged and an error is raised."""
        self._wired(step_id, label)
        self._mutate(lambda: self._drop_transition(step_id, label))

    def retarget_transition(self, step_id: str, label: str, target: str) -> None:
        """Points the transition `label` of `step_id` to another step. The workflow must
        stay valid, otherwise it is left unchanged and an error is raised."""
        wired = self._wired(step_id, label)
        self._step(target)
        self._mutate(lambda: wired.__setitem__(label, target))

    def set_condition(self, step_id: str, label: str, expression: str | None) -> None:
        """Sets the condition of the transition `label` of `step_id` (None or empty: removes
        it, the label becomes a fallback). The workflow must stay valid, otherwise it is left
        unchanged and an error is raised."""
        step = self._step(step_id)
        if label not in step.transitions:
            raise WorkflowError(f"step {step_id!r} has no transition {label!r}")
        if expression and expression.strip():
            condition.parse(expression)
            self._mutate(lambda: step.conditions.__setitem__(label, expression.strip()))
        else:
            step.conditions.pop(label, None)

    def rename_step(self, step_id: str, new_id: str) -> None:
        """Changes the id of a step, updating the transitions leaving it and those targeting
        it. Raises an error (workflow unchanged) if `new_id` is empty or already used."""
        step = self._step(step_id)
        if not new_id:
            raise WorkflowError("new step id must be non-empty")
        if new_id == step_id:
            return
        if new_id in self.steps:
            raise WorkflowError(f"duplicate step id {new_id!r}")
        if new_id in RESERVED:
            raise WorkflowError(f"{new_id!r} is reserved (references), not a valid step id")
        step.id = new_id
        for other in self.steps.values():
            other.rename_reference(step_id, new_id)
            other.conditions = {label: condition.rename(e, step_id, new_id)
                                for label, e in other.conditions.items()}
        self.steps = {(new_id if k == step_id else k): v for k, v in self.steps.items()}
        self.wiring = {(new_id if k == step_id else k):
                       {label: (new_id if t == step_id else t) for label, t in m.items()}
                       for k, m in self.wiring.items()}
        self.initial = new_id if self.initial == step_id else self.initial

    def remove_step(self, step_id: str) -> None:
        """Removes a step, the transitions leaving it and those targeting it (which are
        also undeclared from their source step). The workflow must stay valid, otherwise
        it is left unchanged and an error is raised."""
        self._step(step_id)

        def apply() -> None:
            for sid, labels in list(self.wiring.items()):
                for label, target in list(labels.items()):
                    if target == step_id and sid != step_id:
                        self._drop_transition(sid, label)
            self.wiring.pop(step_id, None)
            del self.steps[step_id]
        self._mutate(apply)

    def _step(self, step_id: str) -> Step:
        try:
            return self.steps[step_id]
        except KeyError:
            raise WorkflowError(f"unknown step {step_id!r}") from None

    def _wired(self, step_id: str, label: str) -> dict[str, str]:
        """The wiring of `step_id`, which must hold `label`."""
        self._step(step_id)
        wired = self.wiring.get(step_id, {})
        if label not in wired:
            raise WorkflowError(f"step {step_id!r} has no wired transition {label!r}")
        return wired

    def _drop_transition(self, step_id: str, label: str) -> None:
        step = self.steps[step_id]
        del self.wiring[step_id][label]
        if not self.wiring[step_id]:
            del self.wiring[step_id]
        if label in step.transitions:
            step.transitions.remove(label)
        step.conditions.pop(label, None)

    def _mutate(self, apply: Callable[[], None]) -> None:
        """Applies `apply` then re-validates; restores the previous state on failure."""
        steps = dict(self.steps)
        wiring = {sid: dict(m) for sid, m in self.wiring.items()}
        declared = {sid: (list(s.transitions), dict(s.conditions))
                    for sid, s in self.steps.items()}
        try:
            apply()
            self._validate()
        except Exception:
            self.steps, self.wiring = steps, wiring
            for sid, (labels, conditions) in declared.items():
                steps[sid].transitions[:] = labels
                steps[sid].conditions = conditions
            raise

    def resolve_transition(self, step: Step, output: Data,
                           context: dict | None = None) -> tuple[str, Data]:
        """Returns (label emitted by `step`, data to pass on without the reserved key).
        The label is the one the step set, else the first whose condition holds (evaluated
        in `context`, where the step's id maps to `data`), else its single fallback."""
        data = dict(output)
        label = data.pop(TRANSITION_KEY, None)
        if label is None:
            scope = {**(context or {}), step.id: data}
            for candidate in step.transitions:
                if candidate not in step.conditions:
                    continue
                try:
                    holds = condition.evaluate(step.conditions[candidate], scope)
                except StepError as e:
                    raise WorkflowError(f"step {step.id!r}, transition {candidate!r}: {e}") from e
                if holds:
                    label = candidate
                    break
        if label is None:
            fallback = [t for t in step.transitions if t not in step.conditions]
            if len(fallback) != 1:
                raise WorkflowError(
                    f"step {step.id!r}: no transition condition holds and there is no single "
                    f"fallback label" if step.conditions else
                    f"step {step.id!r} must set {TRANSITION_KEY!r} "
                    f"(one of {sorted(step.transitions)})")
            label = fallback[0]
        if label not in step.transitions:
            raise WorkflowError(f"step {step.id!r} emitted unknown transition {label!r} "
                                f"(known: {sorted(step.transitions)})")
        return label, data

    def run(self, input: Data | str | None = None,
            on_event: Callable[[str, str, str | None, str | None], None] | None = None) -> Data:
        """Runs the workflow. While it runs, relative sub-workflow paths are relative to the
        directory of its file (`source`), if it was loaded from one. `on_event(event, step_id, label, target)` is called with
        event "enter" before a step runs, "output" with the data it returned as `target`,
        "debug" when that output holds a `debug` value and "transition" after it emitted a
        label. Without `on_event`, the run reports to the
        sink of the run it is nested in, if any (see `events.py`): sub-workflows (boxes,
        workflow steps, parallel_for_each runs) report with prefixed step ids.

        Each step gets a context for its `{{...}}` references: `input` (this workflow's
        input), `previous` (the step's own input), by step id the latest data each step
        passed on and, under `history`, all the data each step passed on (oldest first).
        Nested workflows (boxes) get their own context. A plain-string input becomes
        `{"output": text}`, so `{{input}}` renders as that text."""
        token = _BASE_DIR.set(self.source.parent) if self.source else None
        try:
            with events.sink(on_event or events.current()) as sink:
                return self._run(input, sink)
        finally:
            if token is not None:
                _BASE_DIR.reset(token)

    def _run(self, input: Data | str | None, on_event) -> Data:
        data: Data = {OUTPUT_KEY: input} if isinstance(input, str) else dict(input or {})
        history: dict[str, list[Data]] = {sid: [] for sid in self.steps}
        context: dict = {INPUT_REF: data, HISTORY_REF: history}
        current = self.initial
        for _ in range(self.max_steps):
            step = self.steps[current]
            if on_event:
                on_event("enter", step.id, None, None)
            context[PREVIOUS_REF] = data
            data = step.run(data, context)
            if on_event:
                on_event("output", step.id, None, data)
            if on_event and isinstance(data, dict) and data.get(DEBUG_KEY):
                on_event("debug", step.id, None, data[DEBUG_KEY])
            if isinstance(step, FinalStep):
                return data
            label, data = self.resolve_transition(step, data, context)
            context[step.id] = data
            history[step.id].append(data)
            current = self.wiring[step.id][label]
            if on_event:
                on_event("transition", step.id, label, current)
        raise WorkflowError(f"exceeded max_steps={self.max_steps} (infinite loop?)")

    @classmethod
    def from_dict(cls, data: dict) -> "Workflow":
        """JSON: {"name", "max_steps", "steps": [{"kind", "id", "transitions": [labels], ...}],
        "transitions": {step id: {label: target step id}}}."""
        if not isinstance(data, dict):
            raise WorkflowError("workflow must be a JSON object")
        extra = set(data) - {"name", "max_steps", "steps", "transitions"}
        if extra:
            raise WorkflowError(f"unknown workflow fields {sorted(extra)}")
        if "steps" not in data:
            raise WorkflowError("workflow has no `steps`")
        steps = [create_step(s) for s in data["steps"]]
        wiring = data.get("transitions", {})
        if not (isinstance(wiring, dict) and all(
                isinstance(m, dict) and all(isinstance(t, str) for t in m.values())
                for m in wiring.values())):
            raise WorkflowError("`transitions` must map step ids to {label: target step id}")
        return cls(steps, wiring, data.get("name", ""), data.get("max_steps", 1000))

    def to_dict(self) -> dict:
        """Inverse of `from_dict`."""
        return {"name": self.name, "max_steps": self.max_steps,
                "steps": [s.to_dict() for s in self.steps.values()],
                "transitions": {sid: dict(m) for sid, m in self.wiring.items()}}

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    def save(self, path: str | os.PathLike) -> None:
        Path(path).write_text(self.to_json() + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | os.PathLike) -> "Workflow":
        """Loads a workflow file; it remembers it (`source`), so the relative sub-workflow
        paths of its steps are relative to that file's directory."""
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as e:
            raise WorkflowError(f"cannot read workflow file {str(path)!r}: {e}") from e
        try:
            workflow = cls.from_json(text)
        except json.JSONDecodeError as e:
            raise WorkflowError(f"{str(path)!r} is not valid JSON: {e}") from e
        workflow.source = Path(path).resolve()
        return workflow

    @classmethod
    def from_json(cls, text: str) -> "Workflow":
        return cls.from_dict(json.loads(text))


def descend(wf: Workflow, path: list) -> Workflow:
    """The workflow nested in the chain of box steps `path` (empty: `wf` itself). A
    `parallel_for_each` step with an inline sub-workflow counts as a box."""
    for step_id in path:
        inner = getattr(wf.steps.get(step_id), "workflow", None)
        if not isinstance(inner, Workflow):
            raise WorkflowError(f"{step_id!r} is not a box step")
        wf = inner
    return wf


def move_step(wf: Workflow, src_path: list, dest_path: list, step_id: str,
              new_id: str | None = None) -> None:
    """Moves a step to another level (re-parenting). Its transitions are dropped (they
    pointed into the old level) and its predecessors are rewired to its successor; in the
    new level it is wired to the final step."""
    src, dst = descend(wf, src_path), descend(wf, dest_path)
    step = src._step(step_id)
    if step.kind in ("initial", "final"):
        raise WorkflowError("initial and final steps cannot be moved to another level")
    if dest_path[:len(src_path) + 1] == src_path + [step_id]:
        raise WorkflowError("a box cannot be moved into itself")
    new_id = new_id or step_id
    if new_id in dst.steps:
        raise WorkflowError(f"duplicate step id {new_id!r}")
    # Predecessors are bypassed: they now point to the step's successor.
    successor = next((t for t in src.wiring.get(step_id, {}).values() if t != step_id), None)
    if successor is not None:
        for sid, labels in list(src.wiring.items()):
            for label, target in list(labels.items()):
                if target == step_id and sid != step_id:
                    src.retarget_transition(sid, label, successor)
    src.remove_step(step_id)
    step.id = new_id
    labels = list(step.transitions) or ["next"]
    final = next(s for s in dst.steps.values() if s.kind == "final")
    step.transitions = []
    dst.add_step(step, {label: final.id for label in labels})
