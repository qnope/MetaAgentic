"""Step requesting input from a human."""
from __future__ import annotations

import json
import os
import threading
from typing import Callable

from .base import OUTPUT_KEY, Data, Step, StepError
from .registry import register_step
from . import condition, template

#: Key of the human step's output holding the text shown to the human.
PROMPT_KEY = "prompt"
#: Key of the human step's output holding `[{"question", "answer"}]` (with `questions`).
ANSWERS_KEY = "answers"
#: Answer opening (and closing) a multi-line answer.
MULTILINE = '"""'
#: Prefix of an answer naming a file whose content is the answer (`@@` keeps a literal `@`).
FILE_PREFIX = "@"
#: Held while a human step asks, so that human steps of runs going on at the same time
#: (`parallel_for_each`) ask one after the other instead of mixing their questions.
_TERMINAL = threading.RLock()
#: Reminder shown the first time a human step asks.
ANSWER_HELP = (f"(answer on one line; {MULTILINE} alone to type several lines, ended by "
               f"{MULTILINE}; {FILE_PREFIX}path to answer with a file's content)")


@register_step
class HumanStep(Step):
    """Shows `prompt` to a human; the output is `{"prompt": shown text, "output": answer}`
    (so `{{history.<id>}}` holds question/answer pairs; `{{<id>}}` renders as the answer).
    `prompt` may reference outputs like an agentic prompt (`{{plan}}`, see `template.py`);
    without any reference, the input is shown as JSON after it.

    With `questions`, an expression over references like a condition (`"ask.questions"`)
    giving a list of questions (or one string), the prompt is shown once and the questions
    are asked one at a time: the output also holds `"answers"` (`[{"question", "answer"}]`)
    and `output` is the questions and answers as text.

    An answer is one line, or longer content: `MULTILINE` (three double quotes) alone
    starts a multi-line answer ended by that line again, and `@path` answers with the
    content of that file (relative to the current directory, `~` expanded; `@@text` gives
    the literal `@text`)."""
    kind = "human"

    def __init__(self, id: str, prompt: str = "", questions: str = "",
                 ask: Callable[[str], str] | None = None):
        super().__init__(id)
        if questions:
            condition.parse(questions)
        self.prompt = prompt
        self.questions = questions
        self._ask = ask or input
        self._hinted = False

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
        with _TERMINAL:
            return self._ask_all(message, questions)

    def _ask_all(self, message: str, questions) -> Data:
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
        """Asks for an answer; the first time this step asks, `ANSWER_HELP` is shown too."""
        hint, self._hinted = not self._hinted, True
        prompt = "\n".join(p for p in (message, ANSWER_HELP if hint else "") if p) + "\n> "
        while True:
            answer = self._ask(prompt)
            if answer.strip() == MULTILINE:
                return self._read_lines()
            if answer.startswith(FILE_PREFIX + FILE_PREFIX):
                return answer[1:]
            if not answer.startswith(FILE_PREFIX):
                return answer
            path = os.path.expanduser(answer[1:].strip())
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    return f.read()
            except OSError as e:
                prompt = (f"cannot read {path!r}: {e.strerror or e}. Answer again "
                          f"({FILE_PREFIX}{FILE_PREFIX} for a literal {FILE_PREFIX})\n> ")

    def _read_lines(self) -> str:
        lines = []
        while True:
            try:
                line = self._ask("... ")
            except EOFError:
                break
            if line.strip() == MULTILINE:
                break
            lines.append(line)
        return "\n".join(lines)
