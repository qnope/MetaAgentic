"""Step requesting input from a human."""
from __future__ import annotations

from typing import Callable

from .base import Step
from .registry import register_step



@register_step
class HumanStep(Step):
    """Shows `prompt` and the input to a human, returns their answer."""
    kind = "human"

    def __init__(self, id: str, prompt: str = "", ask: Callable[[str], str] | None = None):
        super().__init__(id)
        self.prompt = prompt
        self._ask = ask or input

    def run(self, input: str) -> str:
        message = "\n\n".join(p for p in (self.prompt, input) if p)
        return self._ask(f"{message}\n> " if message else "> ")
