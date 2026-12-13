"""Step requesting input from a human."""
from __future__ import annotations

import json
from typing import Callable

from .base import OUTPUT_KEY, Data, Step, StepError
from .registry import register_step
from . import template

#: Key of the human step's output holding the text shown to the human.
PROMPT_KEY = "prompt"


@register_step
class HumanStep(Step):
    """Shows `prompt` to a human; the output is `{"prompt": shown text, "output": answer}`
    (so `{{history.<id>}}` holds question/answer pairs; `{{<id>}}` renders as the answer).
    `prompt` may reference outputs like an agentic prompt (`{{plan}}`, see `template.py`);
    without any reference, the input is shown as JSON after it. With `multiline`, the answer
    is read line by line until an empty line."""
    kind = "human"

    def __init__(self, id: str, prompt: str = "", multiline: bool = False,
                 ask: Callable[[str], str] | None = None):
        super().__init__(id)
        if not isinstance(multiline, bool):
            raise StepError(f"human step {id!r}: `multiline` must be a boolean")
        self.prompt = prompt
        self.multiline = multiline
        self._ask = ask or input

    def options(self) -> dict:
        out: dict = {"prompt": self.prompt} if self.prompt else {}
        if self.multiline:
            out["multiline"] = True
        return out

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
        if not self.multiline:
            return {PROMPT_KEY: message, OUTPUT_KEY: self._ask(f"{message}\n> " if message else "> ")}
        header = f"{message}\n(end with an empty line)\n" if message else "(end with an empty line)\n"
        lines = [self._ask(f"{header}> ")]
        while lines[-1]:
            lines.append(self._ask("> "))
        return {PROMPT_KEY: message, OUTPUT_KEY: "\n".join(lines[:-1])}
