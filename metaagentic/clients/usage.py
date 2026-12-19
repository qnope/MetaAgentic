"""What the harness calls cost: tokens and, when the harness tells it, dollars.

A harness printing JSON events ends them with a `result` event that holds its usage
(`read_usage`). The client reports it with `report_usage`; whoever wants the total of a
block of code (a step, a whole run) runs it inside `measure()`:

    with measure() as meter:
        step.run(...)
    meter.usage  # everything the clients reported inside the block

Blocks nest: what is reported inside a step also counts for the box holding it and for the
run. The current meter is a context variable, so the threads of a parallel_for_each, which
copy the context, report to the meter of the step that started them.
"""
from __future__ import annotations

import contextlib
import contextvars
import threading
from dataclasses import dataclass, fields

from .tool_calls import read_json_events

RESULT_EVENT = "result"

# Where each harness writes its token counts in the `usage` of its `result` event:
# Claude and Grok use the Messages names, Cursor its own camelCase ones.
TOKEN_KEYS = {
    "input_tokens": ("input_tokens", "inputTokens"),
    "output_tokens": ("output_tokens", "outputTokens"),
    "cache_read_tokens": ("cache_read_input_tokens", "cacheReadTokens"),
    "cache_write_tokens": ("cache_creation_input_tokens", "cacheWriteTokens"),
}


@dataclass
class Usage:
    """Tokens used by one or several harness calls, and their cost when known."""
    input_tokens: int = 0
    output_tokens: int = 0
    # Input tokens read from the prompt cache, and written to it.
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    # Cost in US dollars. None: no call told its cost.
    cost_usd: float | None = None

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cache_write_tokens += other.cache_write_tokens
        if other.cost_usd is not None:
            self.cost_usd = (self.cost_usd or 0.0) + other.cost_usd

    def is_empty(self) -> bool:
        return self == Usage()

    def to_dict(self) -> dict:
        """The non-zero counts (and the cost when known)."""
        values = {}
        for usage_field in fields(self):
            value = getattr(self, usage_field.name)
            if value:
                values[usage_field.name] = value
        return values

    @classmethod
    def from_dict(cls, values: dict) -> "Usage":
        known_names = {usage_field.name for usage_field in fields(cls)}
        return cls(**{name: value for name, value in values.items() if name in known_names})

    def __str__(self) -> str:
        text = f"{self.input_tokens} in / {self.output_tokens} out tokens"
        cached_tokens = self.cache_read_tokens + self.cache_write_tokens
        if cached_tokens:
            text += f" (+{cached_tokens} cache)"
        if self.cost_usd is not None:
            text += f", ${self.cost_usd:.4f}"
        return text


def metrics_text(metrics: dict) -> str:
    """A `metrics` event (`{"seconds", "usage"}`, see `Workflow.run`) as one line of text:
    `12.3 s, 1200 in / 300 out tokens, $0.0123`."""
    text = f"{metrics.get('seconds', 0):.1f} s"
    if metrics.get("usage"):
        text += f", {Usage.from_dict(metrics['usage'])}"
    return text


def _first_number(values: dict, keys) -> float:
    for key in keys:
        value = values.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
    return 0


def usage_of_result(result_event: dict) -> Usage | None:
    """The usage told by a `result` event, None when it tells none."""
    usage_values = result_event.get("usage")
    if not isinstance(usage_values, dict):
        return None
    usage = Usage()
    for field_name, keys in TOKEN_KEYS.items():
        setattr(usage, field_name, int(_first_number(usage_values, keys)))
    cost = _first_number(result_event, ("total_cost_usd",)) or _first_number(
        usage_values, ("totalCostUSD",))
    if cost:
        usage.cost_usd = float(cost)
    return usage


def read_usage(stdout: str) -> Usage | None:
    """The usage of a harness call, read from the last `result` event it printed; None
    when the output holds no such event."""
    result_events = [json_event for json_event in read_json_events(stdout)
                     if json_event["type"] == RESULT_EVENT]
    if not result_events:
        return None
    return usage_of_result(result_events[-1])


class Meter:
    """Adds up the usage reported inside a `measure()` block."""

    def __init__(self, parent: "Meter | None" = None):
        self.usage = Usage()
        self.parent = parent
        # The runs of a parallel_for_each report from several threads.
        self._lock = threading.Lock()

    def add(self, usage: Usage) -> None:
        with self._lock:
            self.usage.add(usage)
        if self.parent is not None:
            self.parent.add(usage)


_current_meter: contextvars.ContextVar[Meter | None] = contextvars.ContextVar(
    "usage_meter", default=None)


@contextlib.contextmanager
def measure():
    """Block whose harness calls are added up in the meter it gives (and in the meters of
    the blocks around it)."""
    meter = Meter(parent=_current_meter.get())
    token = _current_meter.set(meter)
    try:
        yield meter
    finally:
        _current_meter.reset(token)


def report_usage(usage: Usage) -> None:
    """Called by a client after each harness call."""
    meter = _current_meter.get()
    if meter is not None:
        meter.add(usage)
