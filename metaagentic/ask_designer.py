"""Asks an `ask_user` question in the designer window following the run.

A run launched from the designer ("Exécuter") has no terminal and must not open a new
browser page: its questions are answered in the window that follows it (`RunView`). The
run and the designer are two processes of this computer that share the log folder of the
run, so questions and answers go through files of that folder:

- the run writes `questions/<id>.json`: `{"id", "question", "files", "asked"}`;
- the designer shows each question without an answer, and writes the answer to
  `answers/<id>.json`: `{"output": text, "files": [paths]}` (files sent by the window are
  saved like those of the browser page, `ask_browser.save_uploaded_files`);
- the run, which checks for that file, reads it and goes on.

A form (`ask_questions`, see `ask_form.py`) goes the same way: its question file also has
`"form": {"questions": [{"question", "choices"}], "allow_stop": bool}` and its answer file
`"answers"` (one `{"choices": [picked], "text"}` per question) and `"stopped"`.

The log folder of the run is named by the environment variable `METAAGENTIC_QUESTIONS`,
set by `execute_workflow.py --ask designer`.

Standard library only: this module is imported by every Python script step.
"""
from __future__ import annotations

import os
import secrets
import sys
import time

from .ask_form import questions_as_text
from .json_files import read_json_file, write_json_file

# Environment variable naming the log folder of the run, where questions are written.
QUESTIONS_ENV = "METAAGENTIC_QUESTIONS"
QUESTIONS_FOLDER = "questions"
ANSWERS_FOLDER = "answers"
QUESTION_FILE_EXTENSION = ".json"
SECONDS_BETWEEN_CHECKS = 0.2
OUTPUT_KEY = "output"


def ask_in_designer(question: str, files: list[str] = (),
                    run_folder: str | None = None) -> tuple[str, list[str]]:
    """Writes `question` (shown with the paths of `files`) for the designer window, waits
    for its answer and returns (text, paths of the attached files)."""
    shown_files = [os.fspath(file) for file in files]
    answer = _ask_and_wait({"question": question, "files": shown_files}, run_folder)
    return str(answer.get(OUTPUT_KEY, "")), _attached_files_of(answer)


def ask_form_in_designer(questions: list[dict], allow_stop: bool = False,
                         run_folder: str | None = None) -> dict:
    """Writes `questions` (`[{"question", "choices"}]`) for the designer window, which
    shows them as one form, waits for the answers and returns the reply described in
    `ask_form.py`: `{"answers": [{"choices", "text"}], "files": [paths], "stopped": bool}`."""
    form = {"questions": questions, "allow_stop": bool(allow_stop)}
    answer = _ask_and_wait(
        {"question": questions_as_text(questions), "files": [], "form": form}, run_folder)
    return {"answers": answer.get("answers", []), "files": _attached_files_of(answer),
            "stopped": bool(answer.get("stopped"))}


def _ask_and_wait(question: dict, run_folder: str | None) -> dict:
    """Writes the file of `question` in the log folder of the run, waits for the file of
    its answer and returns what that file holds."""
    run_folder = run_folder or os.environ.get(QUESTIONS_ENV)
    if not run_folder:
        raise RuntimeError(f"ask mode 'designer' needs ${QUESTIONS_ENV} (the log folder of "
                           "the run): launch the run from the designer")
    question_id = _new_question_id()
    os.makedirs(os.path.join(run_folder, QUESTIONS_FOLDER), exist_ok=True)
    write_json_file(_question_path(run_folder, question_id),
                    {"id": question_id, **question, "asked": time.time()})
    print(f"{question['question']}\n(answer in the designer window)", file=sys.stderr,
          flush=True)
    answer_path = _answer_path(run_folder, question_id)
    answer = read_json_file(answer_path)
    # Waiting a little at a time keeps Ctrl+C working on Windows.
    while answer is None:
        time.sleep(SECONDS_BETWEEN_CHECKS)
        answer = read_json_file(answer_path)
    return answer


def _attached_files_of(answer: dict) -> list[str]:
    return [str(file) for file in answer.get("files", [])]


def pending_questions(run_folder: str) -> list[dict]:
    """The questions of the run that have no answer yet, oldest first."""
    try:
        file_names = sorted(os.listdir(os.path.join(run_folder, QUESTIONS_FOLDER)))
    except OSError:
        return []
    questions = []
    for file_name in file_names:
        if not file_name.endswith(QUESTION_FILE_EXTENSION):
            continue
        question_id = file_name[:-len(QUESTION_FILE_EXTENSION)]
        if os.path.exists(_answer_path(run_folder, question_id)):
            continue
        question = read_json_file(_question_path(run_folder, question_id))
        if question is not None:
            questions.append(question)
    return questions


def load_question(run_folder: str, question_id: str) -> dict | None:
    """The question `question_id` of the run, None if there is no such question."""
    if not _is_valid_question_id(question_id):
        return None
    return read_json_file(_question_path(run_folder, question_id))


def answer_question(run_folder: str, question_id: str, text: str,
                    uploaded_files: list, form_answers: list | None = None,
                    stopped: bool = False) -> None:
    """Writes the answer the designer window sent: `text` and `uploaded_files`
    (`[{"name", "data": base64}]`, saved to a new folder); for a form, `form_answers` (one
    `{"choices", "text"}` per question) and `stopped` (the user wants no more questions).
    Raises `ValueError` if there is no such question or if it already has an answer."""
    if load_question(run_folder, question_id) is None:
        raise ValueError(f"unknown question {question_id!r}")
    answer_path = _answer_path(run_folder, question_id)
    if os.path.exists(answer_path):
        raise ValueError("this question already has an answer")
    # Imported only here: the scripts importing this module never save uploads.
    from .ask_browser import save_uploaded_files
    saved_paths = save_uploaded_files(uploaded_files or [])
    os.makedirs(os.path.dirname(answer_path), exist_ok=True)
    write_json_file(answer_path, {OUTPUT_KEY: text, "files": saved_paths,
                                  "answers": form_answers or [], "stopped": bool(stopped)})


def _new_question_id() -> str:
    """A new question id; ids sort in the order the questions were asked."""
    return f"{time.time_ns()}-{secrets.token_hex(3)}"


def _is_valid_question_id(question_id: str) -> bool:
    """Whether `question_id` can be a question id: it must not name a file outside the
    folder of the questions."""
    allowed_characters = set("0123456789abcdef-")
    return bool(question_id) and set(question_id) <= allowed_characters


def _question_path(run_folder: str, question_id: str) -> str:
    return os.path.join(run_folder, QUESTIONS_FOLDER, question_id + QUESTION_FILE_EXTENSION)


def _answer_path(run_folder: str, question_id: str) -> str:
    return os.path.join(run_folder, ANSWERS_FOLDER, question_id + QUESTION_FILE_EXTENSION)
