"""Step requesting input from a human."""
from __future__ import annotations

import json
from typing import Callable

from .base import OUTPUT_KEY, Data, Step
from .registry import register_step



@register_step
class HumanStep(Step):
    """Shows `prompt` and the input (as JSON) to a human; the answer is `{"output": answer}`."""
    kind = "human"

    def __init__(self, id: str, prompt: str = "", ask: Callable[[str], str] | None = None):
        super().__init__(id)
        self.prompt = prompt
        self._ask = ask or input

    def options(self) -> dict:
        return {"prompt": self.prompt} if self.prompt else {}

    def run(self, input: Data) -> Data:
        shown = json.dumps(input, indent=2, ensure_ascii=False) if input else ""
        message = "\n\n".join(p for p in (self.prompt, shown) if p)
        return {OUTPUT_KEY: self._ask(f"{message}\n> " if message else "> ")}
