"""Entry point of a workflow or box."""
from __future__ import annotations

from .base import Data, Step
from .registry import register_step



@register_step
class InitialStep(Step):
    """Entry point of a workflow or box: forwards its input."""
    kind = "initial"

    def run(self, input: Data, context: dict | None = None) -> Data:
        return input
