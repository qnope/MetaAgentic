"""Forced client: every agentic step runs with the same client, whatever its workflow says.

`execute_workflow.py --client NAME` sets it around loading and running the workflow, so the
agentic steps of sub-workflows (workflow steps, parallel_for_each from a file), loaded while
the workflow runs, use it too. It is a context variable, copied to the threads of a
parallel_for_each.
"""
from __future__ import annotations

import contextlib
import contextvars

from ..clients import client_class

# Name of the client every agentic step uses, None to use the one of each step.
_forced_client_name: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "forced_client_name", default=None)


@contextlib.contextmanager
def forced_client(client_name: str | None):
    """Inside the block, agentic steps built from JSON use the client `client_name`.
    With None, each step keeps its own client. An unknown name raises ValueError."""
    if client_name is None:
        yield
        return
    client_class(client_name)
    token = _forced_client_name.set(client_name)
    try:
        yield
    finally:
        _forced_client_name.reset(token)


def with_forced_client(step_fields: dict) -> dict:
    """The JSON fields of an agentic step, changed to use the forced client if there is one.

    Model names belong to a client (`opus` means nothing to Cursor), so a step moved to
    another client loses its `model` and runs with the forced client's default one. Its
    effort is kept when the forced client knows that level and does not need a model for
    it. `client_options` (permission flags, MCP servers) do not depend on the client:
    they are kept."""
    forced_name = _forced_client_name.get()
    if forced_name is None or step_fields.get("client") == forced_name:
        return step_fields
    forced_class = client_class(forced_name)
    changed_fields = dict(step_fields, client=forced_name)
    changed_fields.pop("model", None)
    effort = changed_fields.pop("effort", None)
    effort_is_kept = (effort in forced_class.effort_levels
                      and not forced_class.effort_requires_model)
    if effort_is_kept:
        changed_fields["effort"] = effort
    return changed_fields
