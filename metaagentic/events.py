"""Run events of nested workflows.

While it runs, a workflow tells what happens by calling a listener:
`on_event(event, step_id, label, target)` (see `Workflow.run`).

`Workflow.run` makes its `on_event` the current listener (the "sink"). A step running a
sub-workflow (box, workflow step, parallel_for_each) runs it inside `scope(name)`: the
sub-workflow then reports to the same listener, with its step ids (and its transition
targets) prefixed with `name/`: `review/check` or, for run 2 of a for-each,
`explain[2]/agent`.

The current listener is a context variable: a thread that copies the context keeps its own
prefix.
"""
from __future__ import annotations

import contextlib
import contextvars
from typing import Callable

OnEvent = Callable[[str, str, "str | None", object], None]

# Separator between the name of a sub-workflow's step and the ids of its inner steps.
SEPARATOR = "/"

_current_listener: contextvars.ContextVar[OnEvent | None] = contextvars.ContextVar(
    "on_event", default=None)
# Prefix of the step ids of the sub-workflow running now ("" at the top level), kept even
# when nobody listens: replaying a recorded run (`replay.py`) finds steps by these ids.
_current_prefix: contextvars.ContextVar[str] = contextvars.ContextVar("prefix", default="")


def current() -> OnEvent | None:
    """The listener of the run in progress (None when nobody listens)."""
    return _current_listener.get()


@contextlib.contextmanager
def sink(on_event: OnEvent | None):
    """Inside the block, `on_event` is the current listener."""
    token = _current_listener.set(on_event)
    try:
        yield on_event
    finally:
        _current_listener.reset(token)


def full_step_id(step_id: str) -> str:
    """The id `step_id` has in the events of the run: prefixed with the sub-workflows it
    runs in (`review/check`, `each[2]/agent`)."""
    return _current_prefix.get() + step_id


@contextlib.contextmanager
def scope(name: str):
    """Block in which a sub-workflow runs: its events go to the current listener, with its
    step ids and transition targets prefixed with `name/`."""
    prefix = name + SEPARATOR
    prefix_token = _current_prefix.set(_current_prefix.get() + prefix)
    try:
        with _prefixed_sink(prefix):
            yield
    finally:
        _current_prefix.reset(prefix_token)


def _prefixed_sink(prefix: str):
    parent_listener = _current_listener.get()
    if parent_listener is None:
        return sink(None)

    def report_with_prefix(event, step_id, label, target):
        if event == "transition" and isinstance(target, str):
            target = prefix + target
        parent_listener(event, prefix + step_id, label, target)

    return sink(report_with_prefix)
