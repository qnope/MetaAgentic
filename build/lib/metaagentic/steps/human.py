"""Step requesting input from a human."""
from __future__ import annotations

import json
from typing import Callable

from .base import OUTPUT_KEY, Data, Step, StepError
from .registry import register_step
from . import condition, template

#: Key of the human step's output holding the text shown to the human.
PROMPT_KEY = "prompt"
#: Key of the human step's output holding `[{"question", "answer"}]` (with `questions`).
ANSWERS_KEY = "answers"


@register_step
class HumanStep(Step):
    """Shows `prompt` to a human; the output is `{"prompt": shown text, "output": answer}`
    (so `{{history.<id>}}` holds question/answer pairs; `{{<id>}}` renders as the answer).
    `prompt` may reference outputs like an agentic prompt (`{{plan}}`, see `template.py`);
    without any reference, the input is shown as JSON after it.

    With `questions`, an expression over references like a condition (`"ask.questions"`)
    giving a list of questions (or one string), the prompt is shown once and the questions
    are asked one at a time: the output also holds `"answers"` (`[{"question", "answer"}]`)
    and `output` is the questions and answers as text."""
    kind = "human"

    def __init__(self, id: str, prompt: str = "", questions: str = "",
                 ask: Callable[[str], str] | None = None):
        super().__init__(id)
        if questions:
            condition.parse(questions)
        self.prompt = prompt
        self.questions = questions
        self._ask = ask or input

    def options(self) -> dict:
        out: dict = {"prompt": self.prompt} if self.prompt else {}
        if self.questions:
            out["questions"] = self.questions
        return out

    def references(self) -> set[str]:
        refs = template.references(self.prompt)
        return refs | condition.references(self.questions) if self.questions else refs

    def rename_reference(self, old: str, new: str) -> None:
        self.prompt = template.rename(self.prompt, old, new)
        if self.questions:
            self.questions = condition.rename(self.questions, old, new)

    def run(self, input: Data, context: dict | None = None) -> Data:
        context = context or template.default_context(input)
        try:
            prompt, used = template.render(self.prompt, context)
            questions = condition.value(self.questions, context) if self.questions else None
        except StepError as e:
            raise StepError(f"human step {self.id!r}: {e}") from e
        shown = (json.dumps(input, indent=2, ensure_ascii=False)
                 if input and not used and questions is None else "")
        message = "\n\n".join(p for p in (prompt, shown) if p)
        if questions is None:
            return {PROMPT_KEY: message, OUTPUT_KEY: self._read(message)}
        if isinstance(questions, str):
            questions = [questions]
        if not isinstance(questions, list):
            raise StepError(f"human step {self.id!r}: `questions` must give a list, "
                            f"got {type(questions).__name__}")
        answers = []
        for i, question in enumerate(questions, 1):
            text = template.to_text(question)
            header = f"{message}\n\n" if message and i == 1 else ""
            answers.append({"question": text,
                            "answer": self._read(f"{header}({i}/{len(questions)}) {text}")})
        output = "\n\n".join(f"{a['question']}\n{a['answer']}" for a in answers)
        return {PROMPT_KEY: message, ANSWERS_KEY: answers, OUTPUT_KEY: output}

    def _read(self, message: str) -> str:
        return self._ask(f"{message}\n> " if message else "> ")
