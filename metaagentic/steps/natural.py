"""Step calling a Python function."""
from __future__ import annotations

import importlib
from typing import Callable

from .base import Step, StepError
from .registry import register_step



@register_step
class NaturalStep(Step):
    """Calls a Python function `(input: str) -> str`.

    In JSON, `function` is a "module:attribute" reference; in code, a callable.
    """
    kind = "natural"

    def __init__(self, id: str, function: Callable[[str], str] | str):
        super().__init__(id)
        self.function = _resolve(function) if isinstance(function, str) else function

    def run(self, input: str) -> str:
        return str(self.function(input))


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
