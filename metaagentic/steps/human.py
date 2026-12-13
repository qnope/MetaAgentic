"""Step requesting input from a human."""
from __future__ import annotations

import json
from typing import Callable

from .base import OUTPUT_KEY, Data, Step, StepError
from .registry import register_step
from . import template



@register_step
class HumanStep(Step):
    """Shows `prompt` to a human; the answer is `{"output": answer}`. `prompt` may reference
    outputs like an agentic prompt (`{{plan}}`, see `template.py`); without any reference,
    the input is shown as JSON after it."""
    kind = "human"

    def __init__(self, id: str, prompt: str = "", ask: Callable[[str], str] | None = None):
        super().__init__(id)
        self.prompt = prompt
        self._ask = ask or input

    def options(self) -> dict:
        return {"prompt": self.prompt} if self.prompt else {}

    def references(self) -> set[str]:
        return template.references(self.prompt)

    def rename_reference(self, old: str, new: str) -> None:
        self.prompt = template.rename(self.prompt, old, new)

    def run(self, input: Data, context: dict | None = None) -> Data:
        try:
            prompt, used = template.render(self.prompt, context or template.default_context(input))
        except StepError as e:
            raise StepError(f"human step {self.id!r}: {e}") from e
        shown = json.dumps(input, indent=2, ensure_ascii=False) if input and not used else ""
        message = "\n\n".join(p for p in (prompt, shown) if p)
        return {OUTPUT_KEY: self._ask(f"{message}\n> " if message else "> ")}
