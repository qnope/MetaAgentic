"""Asks an `ask_user` question in a browser window instead of the terminal.

A terminal only passes text. In a browser page the user can also paste an image (a
screenshot), drag and drop files, pick them, and type several lines.

The page can also show a form (`ask_form_in_browser`): several questions, each with
suggested answers to click and a field for another answer (`ask_form.py`).

The page is served by a small web server on this computer only (`127.0.0.1`, a port chosen
by the system), under a random token, and opened with `webbrowser`. The page sends the
answer as `{"text", "files": [{"name", "data": base64}]}` (for a form, also `answers` and
`stopped`): the files are saved under
`<temporary folder>/metaagentic-uploads/<time>-<random>/`.

Standard library only, so it works the same on Linux, macOS and Windows.
"""
from __future__ import annotations

import base64
import html
import json
import mimetypes
import os
import re
import secrets
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from .ask_browser_page import PAGE_TEMPLATE

# Largest answer accepted, in bytes (attached files included, encoded in base64).
MAX_ANSWER = 200 * 1024 * 1024
UPLOADS_FOLDER_NAME = "metaagentic-uploads"
LONGEST_FILE_NAME = 120
CHARACTERS_FORBIDDEN_IN_FILE_NAMES = r'[\\/:*?"<>|\x00-\x1f]'
SECONDS_BETWEEN_CHECKS = 0.2

HTML = "text/html; charset=utf-8"
PLAIN_TEXT = "text/plain"
JSON = "application/json"
ANY_FILE = "application/octet-stream"


class QuestionServer(ThreadingHTTPServer):
    """Web server of one question: it also holds the question and, later, its answer."""
    daemon_threads = True

    def __init__(self, question: str, shown_files: list[str], form: dict | None = None):
        # Port 0: the system chooses a free port.
        super().__init__(("127.0.0.1", 0), QuestionHandler)
        self.question = question
        self.shown_files = shown_files
        # None for a single question, else `{"questions": [...], "allow_stop": bool}`.
        self.form = form
        self.token = secrets.token_urlsafe(16)
        self.was_answered = threading.Event()
        self.answer_text = ""
        self.answer_files: list[str] = []
        # For a form: what the user answered to each question, and whether they asked for
        # no more questions (see the reply in `ask_form.py`).
        self.form_answers: list = []
        self.was_stopped = False

    @property
    def url(self) -> str:
        port = self.server_address[1]
        return f"http://127.0.0.1:{port}/{self.token}/"


class QuestionHandler(BaseHTTPRequestHandler):
    """Answers the requests of the page: the page itself, the files shown with the
    question, and the answer the page sends."""
    server: QuestionServer

    def log_message(self, *arguments):
        """Prints nothing: requests are not logged on the terminal."""

    def send_content(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_not_found(self) -> None:
        self.send_content(404, b"not found", PLAIN_TEXT)

    def do_GET(self):
        path_without_query = self.path.split("?")[0]
        path_parts = path_without_query.strip("/").split("/")
        if path_parts[0] != self.server.token:
            return self.send_not_found()
        if len(path_parts) == 1:
            if not path_without_query.endswith("/"):
                return self.redirect_to_page()
            return self.send_page()
        if len(path_parts) == 3 and path_parts[1] == "file" and path_parts[2].isdigit():
            file_index = int(path_parts[2])
            if file_index < len(self.server.shown_files):
                return self.send_shown_file(self.server.shown_files[file_index])
        self.send_not_found()

    def redirect_to_page(self) -> None:
        """The relative links of the page only work when its address ends with `/`."""
        self.send_response(301)
        self.send_header("Location", f"/{self.server.token}/")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_page(self) -> None:
        page = build_page(self.server.question, self.server.shown_files,
                          self.server.was_answered.is_set(), self.server.form)
        self.send_content(200, page.encode("utf-8"), HTML)

    def send_shown_file(self, path: str) -> None:
        try:
            with open(path, "rb") as shown_file:
                file_content = shown_file.read()
        except OSError:
            return self.send_content(404, b"cannot read the file", PLAIN_TEXT)
        content_type = mimetypes.guess_type(path)[0] or ANY_FILE
        self.send_content(200, file_content, content_type)

    def do_POST(self):
        if self.path.strip("/") != f"{self.server.token}/answer":
            return self.send_not_found()
        answer_length = int(self.headers.get("Content-Length") or 0)
        if answer_length > MAX_ANSWER:
            return self.send_content(413, b"answer too large", PLAIN_TEXT)
        if self.server.was_answered.is_set():
            return self.send_content(409, b"already answered", PLAIN_TEXT)
        try:
            answer = json.loads(self.rfile.read(answer_length).decode("utf-8"))
            self.server.answer_text = str(answer.get("text", ""))
            self.server.answer_files = save_uploaded_files(answer.get("files") or [])
            self.server.form_answers = answer.get("answers") or []
            self.server.was_stopped = bool(answer.get("stopped"))
        except (ValueError, TypeError, AttributeError, OSError) as error:
            return self.send_content(400, f"invalid answer: {error}".encode(), PLAIN_TEXT)
        self.server.was_answered.set()
        self.send_content(200, b'{"ok": true}', JSON)


def ask_in_browser(question: str, files: list[str] = (),
                   opener: Callable[[str], object] = webbrowser.open,
                   announce: Callable[[str], object] = print) -> tuple[str, list[str]]:
    """Shows `question` in a browser page, waits for the answer and returns
    (text, paths of the attached files).

    `files` are shown with the question: images are previewed, other files can be opened.
    `opener` opens the page. `announce` receives a line giving the address of the page, to
    open it by hand if needed."""
    shown_files = [os.fspath(file) for file in files]
    server = QuestionServer(question, shown_files)
    _wait_for_the_answer(server, opener, announce)
    return server.answer_text, server.answer_files


def ask_form_in_browser(questions: list[dict], allow_stop: bool = False,
                        opener: Callable[[str], object] = webbrowser.open,
                        announce: Callable[[str], object] = print) -> dict:
    """Shows `questions` (`[{"question", "choices"}]`) as one form in a browser page, waits
    for the answers and returns the reply described in `ask_form.py`:
    `{"answers": [{"choices", "text"}], "files": [paths], "stopped": bool}`.

    With `allow_stop`, the page has a second button to send the answers and ask for no
    more questions. `opener` and `announce`: see `ask_in_browser`."""
    form = {"questions": questions, "allow_stop": bool(allow_stop)}
    server = QuestionServer("", [], form)
    _wait_for_the_answer(server, opener, announce)
    return {"answers": server.form_answers, "files": server.answer_files,
            "stopped": server.was_stopped}


def _wait_for_the_answer(server: QuestionServer, opener: Callable[[str], object],
                         announce: Callable[[str], object]) -> None:
    """Serves the page of `server`, opens it and returns once the user sent the answer
    (then held by `server`)."""
    serving_thread = threading.Thread(target=server.serve_forever, daemon=True)
    serving_thread.start()
    try:
        announce(f"Answer in your browser: {server.url}")
        try:
            opener(server.url)
        except Exception:
            # No browser: the address announced above can still be opened by hand.
            pass
        # Waiting a little at a time keeps Ctrl+C working on Windows.
        while not server.was_answered.wait(SECONDS_BETWEEN_CHECKS):
            pass
        # Leaves the page the time to receive the confirmation.
        time.sleep(SECONDS_BETWEEN_CHECKS)
    finally:
        server.shutdown()
        server.server_close()


def save_uploaded_files(uploaded_files: list) -> list[str]:
    """Writes the files sent by the page (`{"name", "data": base64}`) to a new folder and
    returns their paths."""
    if not uploaded_files:
        return []
    uploads_folder = os.path.join(tempfile.gettempdir(), UPLOADS_FOLDER_NAME)
    os.makedirs(uploads_folder, exist_ok=True)
    folder = tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=uploads_folder)
    paths = []
    for file_number, uploaded_file in enumerate(uploaded_files, start=1):
        file_name = safe_file_name(str(uploaded_file.get("name") or f"file-{file_number}"))
        path = unused_path(folder, file_name)
        file_content = base64.b64decode(str(uploaded_file.get("data", "")), validate=True)
        with open(path, "wb") as saved_file:
            saved_file.write(file_content)
        paths.append(path)
    return paths


def unused_path(folder: str, file_name: str) -> str:
    """The path of `file_name` in `folder`; when it is taken, a number is added to the
    name (`photo-2.png`, `photo-3.png`...)."""
    name_without_extension, extension = os.path.splitext(file_name)
    path = os.path.join(folder, file_name)
    number = 1
    while os.path.exists(path):
        number += 1
        path = os.path.join(folder, f"{name_without_extension}-{number}{extension}")
    return path


def safe_file_name(file_name: str) -> str:
    """A file name valid on every system: no folder, no forbidden character."""
    name_without_folder = os.path.basename(file_name)
    safe_name = re.sub(CHARACTERS_FORBIDDEN_IN_FILE_NAMES, "_", name_without_folder)
    safe_name = safe_name.strip(" .")
    return safe_name[:LONGEST_FILE_NAME] or "file"


def is_image(path: str) -> bool:
    content_type = mimetypes.guess_type(path)[0] or ""
    return content_type.startswith("image/")


def build_page(question: str, shown_files: list[str], was_answered: bool,
               form: dict | None = None) -> str:
    """The HTML of the page asking `question`, or the questions of `form`."""
    page_config = {
        "files": [{"name": os.path.basename(path), "path": path, "image": is_image(path)}
                  for path in shown_files],
        "question": question,
        "answered": was_answered,
        "form": form,
    }
    # "<" is escaped so that the JSON cannot close the <script> tag that holds it.
    config_json = json.dumps(page_config).replace("<", "\\u003c")
    page = PAGE_TEMPLATE.replace("{{QUESTION}}", html.escape(question))
    return page.replace("{{CONFIG}}", config_json)
