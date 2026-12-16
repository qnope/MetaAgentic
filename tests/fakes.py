"""Test-only step kind, registered like a plugin would: calls a Python function."""
from __future__ import annotations

import importlib
from typing import Callable

from metaagentic.steps import Data, Step, StepError, register_step


@register_step
class FunctionStep(Step):
    """Calls `(input: dict) -> dict`; in JSON, `function` is a "module:attribute" reference."""
    kind = "test_function"

    def __init__(self, id: str, function: Callable[[Data], Data] | str):
        super().__init__(id)
        self.ref = function if isinstance(function, str) else None
        if isinstance(function, str):
            module, _, attr = function.partition(":")
            function = getattr(importlib.import_module(module), attr)
        self.function = function

    def options(self) -> dict:
        if self.ref is None:
            raise StepError(f"step {self.id!r}: a callable cannot be saved")
        return {"function": self.ref}

    def run(self, input: Data, context: dict | None = None) -> Data:
        return self.function(input)
