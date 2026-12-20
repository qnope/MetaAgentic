"""A form: several questions asked to the user at once (`ask_questions` in `ask_user.py`).

Each question can come with suggested answers (`choices`). The user picks one or several
of them, types their own answer, or leaves the question without answer: nothing is
mandatory.

Wherever the form is shown (terminal, browser page, designer window), what the user did
comes back in the same shape, a "reply":
`{"answers": [{"choices": [picked choices], "text": typed text}], "files": [paths],
"stopped": bool}`, with one entry of `answers` per question. `answers_of` turns it into
the `Answers` given to the script.

Standard library only: this module is imported by every Python script step.
"""
from __future__ import annotations

import string
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Key of the text in `Answers.to_dict` (the same as the `OUTPUT_KEY` of the steps).
OUTPUT_KEY = "output"
# Written in `Answers.text` under a question the user left without answer.
NO_ANSWER = "(no answer)"
# Typed in the terminal instead of an answer: the user wants no more questions.
STOP_ANSWER = "/stop"
# In the terminal each choice of a question is named by a letter: a, b, c...
CHOICE_LETTERS = string.ascii_lowercase
MOST_CHOICES = len(CHOICE_LETTERS)


@dataclass
class Answers:
    """What the user answered to `ask_questions`.

    - `answers`: one `{"question": text, "answer": text}` per question, in the order
      asked. The answer is empty when the user left the question without answer.
    - `files`: the files the user attached (absolute paths).
    - `stopped`: whether the user asked for no more questions.

    `str(answers)` is the text of every question followed by its answer.
    `answers.to_dict()` is `{"output": that text, "answers", "files", "stopped"}`, ready to
    be printed as the output of the step: `{{step}}` then renders the text."""
    answers: list[dict] = field(default_factory=list)
    files: list[Path] = field(default_factory=list)
    stopped: bool = False

    @property
    def text(self) -> str:
        questions_with_answers = [f"{entry['question']}\n{entry['answer'] or NO_ANSWER}"
                                  for entry in self.answers]
        return "\n\n".join(questions_with_answers)

    def to_dict(self) -> dict:
        return {OUTPUT_KEY: self.text, "answers": self.answers,
                "files": [str(file) for file in self.files], "stopped": self.stopped}

    @classmethod
    def from_dict(cls, data: dict) -> "Answers":
        files = [Path(file) for file in data.get("files", [])]
        return cls(list(data.get("answers", [])), files, bool(data.get("stopped")))

    def __str__(self) -> str:
        return self.text


def normalized_questions(questions: Any) -> list[dict]:
    """`questions` as a list of `{"question": text, "choices": [texts]}`.

    Each question is given as a text, or as a dict with a `question` and, optionally, its
    `choices`: what an agent writes in its JSON output can be passed as it is."""
    if isinstance(questions, (str, dict)):
        questions = [questions]
    return [_normalized_question(question) for question in questions or []]


def _normalized_question(question: Any) -> dict:
    if not isinstance(question, dict):
        return {"question": str(question), "choices": []}
    choices = question.get("choices") or []
    if isinstance(choices, str):
        choices = [choices]
    choice_texts = [str(choice) for choice in choices]
    choices_without_duplicates = list(dict.fromkeys(choice_texts))
    return {"question": str(question.get("question", "")),
            "choices": choices_without_duplicates[:MOST_CHOICES]}


def answers_of(questions: list[dict], reply: dict) -> Answers:
    """The `Answers` for the `reply` to the form asking `questions` (see the top of this
    file). A question without entry in the reply has an empty answer."""
    reply_entries = reply.get("answers")
    if not isinstance(reply_entries, list):
        reply_entries = []
    answers = []
    for question_index, question in enumerate(questions):
        if question_index < len(reply_entries):
            answer = _answer_text(reply_entries[question_index])
        else:
            answer = ""
        answers.append({"question": question["question"], "answer": answer})
    files = [Path(str(file)) for file in reply.get("files") or []]
    return Answers(answers, files, bool(reply.get("stopped")))


def _answer_text(reply_entry: Any) -> str:
    """The answer to one question: the choices the user picked, then what they typed."""
    if not isinstance(reply_entry, dict):
        return ""
    picked_choices = reply_entry.get("choices")
    if not isinstance(picked_choices, list):
        picked_choices = []
    picked_text = ", ".join(str(choice) for choice in picked_choices)
    typed_text = str(reply_entry.get("text") or "").strip()
    return "\n".join(part for part in (picked_text, typed_text) if part)


def questions_as_text(questions: list[dict]) -> str:
    """The questions of a form, numbered, one per line (to print them, or to show them
    where the form itself cannot be shown)."""
    return "\n".join(f"{number}. {question['question']}"
                     for number, question in enumerate(questions, start=1))


def terminal_question(question: dict, number: int, count: int, allow_stop: bool) -> str:
    """How question `number` of a form of `count` questions is written in the terminal:
    its text, one line per choice, and on the first question how to answer."""
    lines = [f"({number}/{count}) {question['question']}"]
    for letter, choice in zip(CHOICE_LETTERS, question["choices"]):
        lines.append(f"  {letter}. {choice}")
    if number == 1:
        lines.append(_terminal_help(allow_stop))
    return "\n".join(lines)


def _terminal_help(allow_stop: bool) -> str:
    help_parts = ["answer with the letter of a choice, several letters, or your own answer",
                  "empty for no answer"]
    if allow_stop:
        help_parts.append(f"{STOP_ANSWER} for no more questions")
    return "(" + "; ".join(help_parts) + ")"


def typed_reply(typed_text: str, choices: list[str]) -> dict:
    """The reply entry for what the user typed in the terminal under a question: the
    choices named by letters (`a`, `a c` or `a, c`), else the text itself."""
    choice_by_letter = dict(zip(CHOICE_LETTERS, choices))
    typed_words = typed_text.replace(",", " ").lower().split()
    if typed_words and all(word in choice_by_letter for word in typed_words):
        letters_without_duplicates = list(dict.fromkeys(typed_words))
        return {"choices": [choice_by_letter[letter] for letter in letters_without_duplicates],
                "text": ""}
    return {"choices": [], "text": typed_text}
