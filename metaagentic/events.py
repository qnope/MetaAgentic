"""Run events (`on_event(event, step_id, label, target)` of `Workflow.run`) of nested runs.

`Workflow.run` makes its `on_event` the current sink while it runs. A step running a
sub-workflow (box, workflow step, parallel_for_each) runs it inside `scope(name)`: the
sub-workflow's run then reports to the same sink, its step ids (and transition targets)
prefixed with `name/`, e.g. `review/check` or, for run 2 of a for-each, `explain[2]/agent`.
The sink is a context variable: threads that copy the context keep their own scope."""
from __future__ import annotations

import contextlib
import contextvars
from typing import Callable

OnEvent = Callable[[str, str, "str | None", object], None]

#: Separator between a sub-workflow's scope and its step ids.
SEPARATOR = "/"

_SINK: contextvars.ContextVar[OnEvent | None] = contextvars.ContextVar("on_event", default=None)


def current() -> OnEvent | None:
    """The sink of the run in progress (None when nobody listens)."""
    return _SINK.get()


@contextlib.contextmanager
def sink(on_event: OnEvent | None):
    """Makes `on_event` the current sink inside the block."""
    token = _SINK.set(on_event)
    try:
        yield on_event
    finally:
        _SINK.reset(token)


def scope(name: str):
    """Block in which a sub-workflow runs: its events go to the current sink, with step ids
    and transition targets prefixed with `name/`."""
    parent = _SINK.get()
    if parent is None:
        return sink(None)
    prefix = name + SEPARATOR

    def on_event(event, step_id, label, target):
        if event == "transition" and isinstance(target, str):
            target = prefix + target
        parent(event, prefix + step_id, label, target)
    return sink(on_event)
