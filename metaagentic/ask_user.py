"""`ask_user`: lets a script step ask the user something while it runs.

A script step runs in its own process, whose standard input and output belong to the
workflow: the script cannot read the terminal itself. So while the script runs, its step
listens for questions on a local network socket (`AskServer`: this computer only, protected
by a random token). `ask_user` sends the question there, the step asks it to the user (one
question at a time, even when several scripts run in parallel) and sends back the `Answer`:
a text plus attached files (images or anything else).

`ask_user_terminal` asks in the terminal whatever the ask mode (no browser page): the
user answers one line, several lines between two lines `\"\"\"`, and attaches files with
`@path` or the clipboard image with `@clipboard`.

`ask_questions` asks several questions at once, each with suggested answers: one form in
the browser page or the designer window, one question after the other in the terminal
(`ask_form.py`).

A run launched from the designer uses the ask mode "designer": it has no terminal, so every
question, `ask_user_terminal`'s too, is answered in the designer window following the run
(`ask_designer.py`).

Python scripts get `ask_user`, `ask_user_terminal` and `ask_questions` without importing
them. Other
languages run `"$METAAGENTIC_PYTHON" -m metaagentic.ask_user "question" [--file F]...
[--open] [--terminal]`, which prints the answer as JSON (`{"output": text, "files": [...]}`).

Standard library only: this module is imported by every Python script step.
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import socket
import socketserver
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .ask_form import (STOP_ANSWER, Answers, answers_of, normalized_questions,
                       questions_as_text, terminal_question, typed_reply)
from .ask_terminal import (ASK_HELP, BROWSER, CLIPBOARD, FILE_PREFIX, MULTILINE,
                           dropped_paths, read_answer)
from .desktop import clipboard_image, open_file

__all__ = ["ASK_ENV", "ASK_HELP", "ASK_MODES", "ASK_MODE_ENV", "ASK_TOKEN_ENV", "Answer",
           "Answers", "AskServer", "Asker", "BROWSER", "BROWSER_MODE", "CLIPBOARD",
           "DEFAULT_ASK_MODE", "DESIGNER_MODE",
           "FILE_PREFIX", "MULTILINE", "PYTHON_ENV", "TERMINAL", "TERMINAL_MODE",
           "ask_questions", "ask_user",
           "ask_user_terminal", "clipboard_image", "dropped_paths", "open_file",
           "read_answer"]

# Key of the text in `Answer.to_dict` (the same as the `OUTPUT_KEY` of the steps).
OUTPUT_KEY = "output"
# Environment variable holding the `host:port` where the step listens for questions.
ASK_ENV = "METAAGENTIC_ASK"
# Environment variable holding the token that must come with each question.
ASK_TOKEN_ENV = "METAAGENTIC_ASK_TOKEN"
# Environment variable naming the Python that runs the workflow (to run
# `-m metaagentic.ask_user` from a script in another language).
PYTHON_ENV = "METAAGENTIC_PYTHON"
# Environment variable choosing where questions are asked: "browser" (a page where images
# can be pasted and files dropped, see `ask_browser.py`), "terminal" (e.g. over SSH) or
# "designer" (the designer window following the run, see `ask_designer.py`).
ASK_MODE_ENV = "METAAGENTIC_ASK_MODE"
BROWSER_MODE = "browser"
TERMINAL_MODE = "terminal"
DESIGNER_MODE = "designer"
ASK_MODES = (BROWSER_MODE, TERMINAL_MODE, DESIGNER_MODE)
DEFAULT_ASK_MODE = BROWSER_MODE
# File extensions counted as images by `Answer.images`.
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg",
                            ".tif", ".tiff", ".ico", ".heic"})
# Held while a question is asked, so that scripts running at the same time
# (`parallel_for_each`) ask one after the other instead of mixing their questions.
TERMINAL = threading.RLock()


@dataclass
class Answer:
    """What the user answered: a `text` and the `files` they attached (absolute paths).

    `str(answer)` is the text. `answer.to_dict()` is `{"output": text, "files": [paths]}`,
    ready to be printed as the output of the step: `{{step}}` then renders the text."""
    text: str = ""
    files: list[Path] = field(default_factory=list)

    @property
    def images(self) -> list[Path]:
        """The attached files that are images (told by their extension)."""
        return [file for file in self.files if file.suffix.lower() in IMAGE_SUFFIXES]

    def to_dict(self) -> dict:
        return {OUTPUT_KEY: self.text, "files": [str(file) for file in self.files]}

    @classmethod
    def from_dict(cls, data: dict) -> "Answer":
        files = [Path(file) for file in data.get("files", [])]
        return cls(data.get(OUTPUT_KEY, ""), files)

    def __str__(self) -> str:
        return self.text

    def __bool__(self) -> bool:
        return bool(self.text or self.files)


def ask_user(question: str, files: Iterable[str | os.PathLike] = (),
             open_files: bool = False) -> Answer:
    """Asks `question` to the user and returns their `Answer` (text and attached files).

    The paths of `files` are shown with the question. With `open_files`, each file is also
    opened with the default application of the system (an image viewer...).

    Inside a script step the question is sent to the step, which asks it. Elsewhere it is
    asked directly."""
    return _ask(question, files, open_files, mode=None)


def ask_user_terminal(question: str, files: Iterable[str | os.PathLike] = (),
                      open_files: bool = False) -> Answer:
    """Like `ask_user`, but always asks in the terminal, never in a browser page.

    The user answers one line, or several lines between two lines `\"\"\"`; a line `@path`
    attaches that file and a line `@clipboard` the image of the clipboard (a screenshot)."""
    return _ask(question, files, open_files, mode=TERMINAL_MODE)


def ask_questions(questions: Iterable[str | dict], allow_stop: bool = False) -> Answers:
    """Asks several questions at once and returns the `Answers` of the user.

    Each question is a text, or a dict `{"question": text, "choices": [suggested answers]}`:
    the user picks one or several choices, types their own answer, or leaves the question
    without answer. With `allow_stop`, the user can also ask for no more questions
    (`answers.stopped`).

    In a browser page or in the designer window the questions are shown together, as one
    form. In the terminal they are asked one after the other."""
    questions = normalized_questions(questions)
    if not os.environ.get(ASK_ENV):
        return Asker(input).ask_questions(questions, allow_stop)
    reply = _ask_the_step({"questions": questions, "allow_stop": bool(allow_stop)})
    return Answers.from_dict(reply)


def _ask(question: str, files: Iterable[str | os.PathLike], open_files: bool,
         mode: str | None) -> Answer:
    """Asks `question` in `mode` (None: the step's ask mode, see `Asker`)."""
    file_paths = [os.path.abspath(os.path.expanduser(os.fspath(file))) for file in files]
    if not os.environ.get(ASK_ENV):
        return Asker(input).ask(question, file_paths, open_files, mode)
    reply = _ask_the_step({"question": str(question), "files": file_paths,
                           "open": bool(open_files), "mode": mode})
    return Answer.from_dict(reply)


def _ask_the_step(request: dict) -> dict:
    """Sends `request` to the step running this script (its `AskServer`) and returns the
    reply. Raises `RuntimeError` when the step could not get an answer."""
    host, _, port = os.environ[ASK_ENV].rpartition(":")
    request_with_token = {"token": os.environ.get(ASK_TOKEN_ENV, ""), **request}
    with socket.create_connection((host, int(port))) as connection:
        connection.sendall(_to_json_line(request_with_token))
        with connection.makefile("r", encoding="utf-8") as reply_stream:
            reply = json.loads(reply_stream.readline() or "{}")
    if "error" in reply or OUTPUT_KEY not in reply:
        raise RuntimeError(f"ask_user: {reply.get('error', 'no answer')}")
    return reply


def _to_json_line(data: dict) -> bytes:
    return json.dumps(data).encode("utf-8") + b"\n"


def _print_on_error_output(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


class Asker:
    """Asks questions to the user, in the terminal or in a browser page.

    - `ask`: reads one line typed by the user, like `input`.
    - `opener`: opens a file with its default application.
    - `paste`: saves the clipboard image and returns its path (`clipboard_image` by
      default).
    - `browser`: asks a question in a browser page (`ask_browser.ask_in_browser` by
      default).
    - `designer`: asks a question in the designer window following the run
      (`ask_designer.ask_in_designer` by default).
    - `mode`: "terminal", "browser" or "designer". None: the `METAAGENTIC_ASK_MODE`
      environment variable, else `DEFAULT_ASK_MODE`."""

    def __init__(self, ask: Callable[[str], str],
                 opener: Callable[[str], None] = open_file,
                 paste: Callable[[], str | None] | None = None,
                 browser: Callable[[str, list[str]], tuple[str, list[str]]] | None = None,
                 mode: str | None = None,
                 designer: Callable[[str, list[str]], tuple[str, list[str]]] | None = None):
        self._read_line = ask
        self._open_file = opener
        self._paste_clipboard_image = paste
        self._ask_in_browser = browser
        self._ask_in_designer = designer
        self.mode = mode
        self._help_was_shown = False

    def browser(self, question: str, files: list[str]) -> tuple[str, list[str]]:
        """Asks `question` in a browser page; returns (text, paths of attached files)."""
        if self._ask_in_browser:
            return self._ask_in_browser(question, list(files))
        # Imported only when needed: scripts import this module and rarely need the page.
        from .ask_browser import ask_in_browser
        return ask_in_browser(question, list(files), announce=_print_on_error_output)

    def designer(self, question: str, files: list[str]) -> tuple[str, list[str]]:
        """Asks `question` in the designer window; returns (text, paths of attached files)."""
        if self._ask_in_designer:
            return self._ask_in_designer(question, list(files))
        from .ask_designer import ask_in_designer
        return ask_in_designer(question, list(files))

    def ask(self, question: str, files: list[str] = (), open_files: bool = False,
            mode: str | None = None) -> Answer:
        """Asks `question`, shown with the paths of `files`, and returns the answer.

        `mode` ("terminal" for `ask_user_terminal`) wins over the asker's own mode, except
        the mode "designer": a run launched from the designer has no terminal."""
        mode = self._mode_to_ask_in(mode)
        with TERMINAL:
            if mode == DESIGNER_MODE:
                text, attached_paths = self.designer(question, files)
            elif mode == BROWSER_MODE:
                _print_on_error_output(question)
                text, attached_paths = self.browser(question, files)
            else:
                text, attached_paths = self._ask_in_terminal(question, files, open_files)
        return Answer(text, [Path(path) for path in attached_paths])

    def _mode_to_ask_in(self, wanted_mode: str | None) -> str:
        """The mode a question is asked in: `wanted_mode` if given, else the asker's own
        mode. The mode "designer" always wins: such a run has no terminal."""
        configured_mode = self.mode or os.environ.get(ASK_MODE_ENV) or DEFAULT_ASK_MODE
        if configured_mode == DESIGNER_MODE:
            mode = DESIGNER_MODE
        else:
            mode = wanted_mode or configured_mode
        if mode not in ASK_MODES:
            raise ValueError(
                f"unknown ask mode {mode!r} (expected one of {', '.join(ASK_MODES)})")
        return mode

    def ask_questions(self, questions: Iterable[str | dict],
                      allow_stop: bool = False) -> Answers:
        """Asks `questions` at once (see `ask_questions`) and returns the answers."""
        questions = normalized_questions(questions)
        if not questions:
            return Answers()
        mode = self._mode_to_ask_in(None)
        with TERMINAL:
            if mode == DESIGNER_MODE:
                reply = self.designer_form(questions, allow_stop)
            elif mode == BROWSER_MODE:
                _print_on_error_output(questions_as_text(questions))
                reply = self.browser_form(questions, allow_stop)
            else:
                reply = self._ask_form_in_terminal(questions, allow_stop)
        return answers_of(questions, reply)

    def browser_form(self, questions: list[dict], allow_stop: bool) -> dict:
        """Asks `questions` as one form in a browser page; returns the reply
        (`ask_form.py`)."""
        from .ask_browser import ask_form_in_browser
        return ask_form_in_browser(questions, allow_stop, announce=_print_on_error_output)

    def designer_form(self, questions: list[dict], allow_stop: bool) -> dict:
        """Asks `questions` as one form in the designer window; returns the reply
        (`ask_form.py`)."""
        from .ask_designer import ask_form_in_designer
        return ask_form_in_designer(questions, allow_stop)

    def _ask_form_in_terminal(self, questions: list[dict], allow_stop: bool) -> dict:
        """Asks `questions` one after the other in the terminal; returns the reply
        (`ask_form.py`). After `/stop`, the questions left are not asked."""
        reply_entries: list[dict] = []
        attached_paths: list[str] = []
        was_stopped = False
        for number, question in enumerate(questions, start=1):
            shown_question = terminal_question(question, number, len(questions), allow_stop)
            typed_text, paths = self._ask_in_terminal(shown_question, [], False)
            if allow_stop and typed_text.strip() == STOP_ANSWER:
                was_stopped = True
                break
            reply_entries.append(typed_reply(typed_text, question["choices"]))
            attached_paths.extend(paths)
        return {"answers": reply_entries, "files": attached_paths, "stopped": was_stopped}

    def _ask_in_terminal(self, question: str, files: list[str], open_files: bool
                         ) -> tuple[str, list[str]]:
        prompt_parts = [question]
        if files:
            prompt_parts.append("Files:\n" + "\n".join(f"  {file}" for file in files))
        if open_files:
            for file in files:
                try:
                    self._open_file(file)
                except OSError as error:
                    prompt_parts.append(f"(cannot open {file}: {error.strerror or error})")
        if not self._help_was_shown:
            self._help_was_shown = True
            prompt_parts.append(ASK_HELP)
        prompt = "\n".join(part for part in prompt_parts if part) + "\n> "

        def ask_in_browser_instead() -> tuple[str, list[str]]:
            return self.browser(question, files)

        return read_answer(self._read_line, prompt, self._paste_clipboard_image,
                           ask_in_browser_instead)


class _QuestionHandler(socketserver.StreamRequestHandler):
    """Answers one question received by an `AskServer`: reads the question (a JSON line),
    asks it and writes the answer back (a JSON line)."""

    def handle(self):
        ask_server: AskServer = self.server.ask_server
        try:
            request = json.loads(self.rfile.readline().decode("utf-8"))
            received_token = str(request.get("token", ""))
            if not hmac.compare_digest(received_token, ask_server.token):
                raise PermissionError("bad token")
            reply = _answer_of_the_user(ask_server.asker, request).to_dict()
        except (EOFError, KeyboardInterrupt):
            reply = {"error": "no answer (input closed)"}
        except Exception as error:
            # The script receives the error and fails with it.
            reply = {"error": f"{type(error).__name__}: {error}"}
        self.wfile.write(_to_json_line(reply))


def _answer_of_the_user(asker: Asker, request: dict) -> Answer | Answers:
    """Asks what `request` (sent by `ask_user` or `ask_questions`) holds, with `asker`."""
    if "questions" in request:
        return asker.ask_questions(request["questions"], bool(request.get("allow_stop")))
    return asker.ask(str(request.get("question", "")),
                     [str(file) for file in request.get("files", [])],
                     bool(request.get("open")),
                     request.get("mode"))


class AskServer:
    """Receives the `ask_user` questions of a script while it runs, and asks them with
    `asker`. Used with `with`: it listens inside the block.

    `env` holds the environment variables telling `ask_user` where to send questions."""

    def __init__(self, asker: Asker):
        self.asker = asker
        self.token = secrets.token_hex(16)
        # Port 0: the system chooses a free port.
        self._socket_server = socketserver.ThreadingTCPServer(
            ("127.0.0.1", 0), _QuestionHandler)
        self._socket_server.daemon_threads = True
        self._socket_server.ask_server = self
        host, port = self._socket_server.server_address[:2]
        self.env = {ASK_ENV: f"{host}:{port}", ASK_TOKEN_ENV: self.token,
                    PYTHON_ENV: sys.executable}

    def __enter__(self) -> "AskServer":
        listening_thread = threading.Thread(
            target=self._socket_server.serve_forever, daemon=True)
        listening_thread.start()
        return self

    def __exit__(self, *exception_details) -> None:
        self._socket_server.shutdown()
        self._socket_server.server_close()


def main(argv: list[str] | None = None) -> int:
    """`python -m metaagentic.ask_user "question"`: asks and prints the answer as JSON."""
    import argparse
    parser = argparse.ArgumentParser(
        prog="python -m metaagentic.ask_user",
        description="Asks the user a question from a script step; prints the answer as JSON "
                    '({"output": text, "files": [...]}).')
    parser.add_argument("question")
    parser.add_argument("--file", action="append", default=[], dest="files",
                        help="file shown with the question (repeatable)")
    parser.add_argument("--open", action="store_true",
                        help="open the files with the default application")
    parser.add_argument("--terminal", action="store_true",
                        help="ask in the terminal, never in a browser page")
    arguments = parser.parse_args(argv)
    ask = ask_user_terminal if arguments.terminal else ask_user
    answer = ask(arguments.question, arguments.files, arguments.open)
    sys.stdout.write(json.dumps(answer.to_dict(), ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
