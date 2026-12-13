"""Step calling a Python function."""
from __future__ import annotations

import importlib
from typing import Callable

from .base import Data, Step, StepError
from .registry import register_step



@register_step
class NaturalStep(Step):
    """Calls a Python function `(input: dict) -> dict`.

    In JSON, `function` is a "module:attribute" reference; in code, a callable.
    """
    kind = "natural"

    def __init__(self, id: str, function: Callable[[Data], Data] | str):
        super().__init__(id)
        self.ref = function if isinstance(function, str) else None
        self.function = _resolve(function) if isinstance(function, str) else function

    def options(self) -> dict:
        if self.ref is None:
            raise StepError(f"natural step {self.id!r}: only a 'module:attribute' function "
                            f"reference can be saved, not a callable")
        return {"function": self.ref}

    def run(self, input: Data, context: dict | None = None) -> Data:
        result = self.function(input)
        if not isinstance(result, dict):
            raise StepError(f"natural step {self.id!r}: function must return a dict, "
                            f"got {type(result).__name__}")
        return result


def identity(input: Data) -> Data:
    """Default function of a new natural step: passes its input on unchanged."""
    return input


def _resolve(ref: str) -> Callable:
    module, _, attr = ref.partition(":")
    if not module or not attr:
        raise StepError(f"function reference {ref!r} must look like 'module:attribute'")
    try:
        obj = importlib.import_module(module)
        for part in attr.split("."):
            obj = getattr(obj, part)
    except (ImportError, AttributeError) as e:
        raise StepError(f"cannot resolve function {ref!r}: {e}") from e
    return obj
