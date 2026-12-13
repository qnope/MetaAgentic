"""Exit point of a workflow or box."""
from __future__ import annotations

from .base import Data, Step
from .registry import register_step



@register_step
class FinalStep(Step):
    """Exit point of a workflow or box: its input is the result."""
    kind = "final"

    def run(self, input: Data, context: dict | None = None) -> Data:
        return input
