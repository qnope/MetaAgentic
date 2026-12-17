"""`ask_user`: lets a script step ask the user something while it runs.

A script step runs in its own process, whose stdin and stdout belong to the workflow, so it
cannot read the terminal itself. While it runs, the step serves questions on a local TCP
socket (`AskServer`, 127.0.0.1 only, guarded by a random token) named by the environment
variables `ASK_ENV` and `ASK_TOKEN_ENV`; `ask_user` sends the question there and the step asks
it on the terminal (one question at a time, even from parallel runs: `TERMINAL`) and sends the
answer back as an `Answer`: text plus attached files (images or anything else).

Python scripts get `ask_user` without importing it. Other languages run
`"$METAAGENTIC_PYTHON" -m metaagentic.ask_user "question" [--file F]... [--open]`, which
prints the answer as JSON (`{"output": text, "files": [...]}`).

This module is imported by every Python script: stdlib only, the rest is imported lazily.
"""
from __future__ import annotations

import errno
import hmac
import json
import os
import secrets
import socket
import socketserver
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

#: Key of the answer's text in `Answer.to_dict` (the steps' `OUTPUT_KEY`, kept stdlib-only).
OUTPUT_KEY = "output"
#: Environment variable holding `host:port` of the step's question server.
ASK_ENV = "METAAGENTIC_ASK"
#: Environment variable holding the token the question server expects.
ASK_TOKEN_ENV = "METAAGENTIC_ASK_TOKEN"
#: Environment variable naming the Python running the workflow (for `-m metaagentic.ask_user`).
PYTHON_ENV = "METAAGENTIC_PYTHON"
#: File extensions counted as images by `Answer.images`.
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg",
                            ".tif", ".tiff", ".ico", ".heic"})
#: Answer opening (and closing) a multi-line answer.
MULTILINE = '"""'
#: Prefix of an answer line attaching a file (`@@` keeps a literal `@`).
FILE_PREFIX = "@"
#: Reminder shown the first time a script step asks.
ASK_HELP = (f"(answer on one line; {MULTILINE} alone to type several lines, ended by "
            f"{MULTILINE}; a line {FILE_PREFIX}path attaches a file, {FILE_PREFIX}{FILE_PREFIX} "
            f"for a literal {FILE_PREFIX})")
#: Held while a question is asked, so that scripts running at the same time
#: (`parallel_for_each`) ask one after the other instead of mixing their questions.
TERMINAL = threading.RLock()


@dataclass
class Answer:
    """What the user answered: `text` and the `files` they attached (absolute paths).

    `str(answer)` is the text; `answer.images` the attached images; `answer.to_dict()` a
    JSON-ready `{"output": text, "files": [paths]}`, ready to be printed as the step's output
    (`{{step}}` then renders as the text, `step.files` lists the files)."""
    text: str = ""
    files: list[Path] = field(default_factory=list)

    @property
    def images(self) -> list[Path]:
        return [f for f in self.files if f.suffix.lower() in IMAGE_SUFFIXES]

    def to_dict(self) -> dict:
        return {OUTPUT_KEY: self.text, "files": [str(f) for f in self.files]}

    @classmethod
    def from_dict(cls, data: dict) -> "Answer":
        return cls(data.get(OUTPUT_KEY, ""), [Path(f) for f in data.get("files", [])])

    def __str__(self) -> str:
        return self.text

    def __bool__(self) -> bool:
        return bool(self.text or self.files)


def ask_user(question: str, files: Iterable[str | os.PathLike] = (),
             open_files: bool = False) -> Answer:
    """Asks `question` to the user and returns their `Answer` (text and attached files).

    `files` are shown with the question (their paths), and opened with the system's default
    application (an image viewer, ...) when `open_files` is true. Inside a script step the
    question goes through the step (`ASK_ENV`); elsewhere it is asked on this terminal."""
    paths = [os.path.abspath(os.path.expanduser(os.fspath(f))) for f in files]
    address = os.environ.get(ASK_ENV)
    if not address:
        return Asker(input).ask(question, paths, open_files)
    host, _, port = address.rpartition(":")
    request = {"token": os.environ.get(ASK_TOKEN_ENV, ""), "question": str(question),
               "files": paths, "open": bool(open_files)}
    with socket.create_connection((host, int(port))) as conn:
        conn.sendall(json.dumps(request).encode("utf-8") + b"\n")
        with conn.makefile("r", encoding="utf-8") as reply:
            data = json.loads(reply.readline() or "{}")
    if "error" in data or OUTPUT_KEY not in data:
        raise RuntimeError(f"ask_user: {data.get('error', 'no answer')}")
    return Answer.from_dict(data)


def open_file(path: str) -> None:
    """Opens `path` with the system's default application, without waiting for it."""
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
        return
    command = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([command, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


class Asker:
    """Asks questions with `ask` (like `input`): the first one shows `ASK_HELP`."""

    def __init__(self, ask: Callable[[str], str],
                 opener: Callable[[str], None] = open_file):
        self._ask, self._open = ask, opener
        self._hinted = False

    def ask(self, question: str, files: list[str] = (), open_files: bool = False) -> Answer:
        with TERMINAL:
            parts = [question]
            if files:
                parts.append("Files:\n" + "\n".join(f"  {f}" for f in files))
            for f in files if open_files else ():
                try:
                    self._open(f)
                except OSError as e:
                    parts.append(f"(cannot open {f}: {e.strerror or e})")
            hint, self._hinted = not self._hinted, True
            if hint:
                parts.append(ASK_HELP)
            prompt = "\n".join(p for p in parts if p) + "\n> "
            text, paths = read_answer(self._ask, prompt)
        return Answer(text, [Path(p) for p in paths])


def read_answer(ask: Callable[[str], str], prompt: str) -> tuple[str, list[str]]:
    """Asks with `ask(prompt)` until the answer is valid; returns `(text, files)`.

    `MULTILINE` alone starts a multi-line answer, ended by that line again. A line `@path`
    (alone or in a multi-line answer; relative to the current directory, `~` expanded)
    attaches that file: its absolute path goes to `files`, the other lines make the text.
    `@@text` is the literal `@text`; a missing file asks again."""
    while True:
        answer = ask(prompt)
        lines = _read_lines(ask) if answer.strip() == MULTILINE else [answer]
        text, files, error = [], [], None
        for line in lines:
            if not line.startswith(FILE_PREFIX):
                text.append(line)
            elif line.startswith(FILE_PREFIX + FILE_PREFIX):
                text.append(line[1:])
            else:
                path = os.path.abspath(os.path.expanduser(line[1:].strip()))
                if not os.path.isfile(path):
                    error = f"cannot read {path!r}: {os.strerror(errno.ENOENT)}"
                    break
                files.append(path)
        if error is None:
            return "\n".join(text), files
        prompt = (f"{error}. Answer again "
                  f"({FILE_PREFIX}{FILE_PREFIX} for a literal {FILE_PREFIX})\n> ")


def _read_lines(ask: Callable[[str], str]) -> list[str]:
    lines = []
    while True:
        try:
            line = ask("... ")
        except EOFError:
            break
        if line.strip() == MULTILINE:
            break
        lines.append(line)
    return lines


class AskServer:
    """Serves `ask_user` questions while a script step runs (a context manager).

    `env` holds the environment variables telling `ask_user` where to send them."""

    def __init__(self, asker: Asker):
        self.token = secrets.token_hex(16)
        server = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    request = json.loads(self.rfile.readline().decode("utf-8"))
                    if not hmac.compare_digest(str(request.get("token", "")), server.token):
                        raise PermissionError("bad token")
                    answer = asker.ask(str(request.get("question", "")),
                                       [str(f) for f in request.get("files", [])],
                                       bool(request.get("open")))
                    reply = answer.to_dict()
                except (EOFError, KeyboardInterrupt):
                    reply = {"error": "no answer (input closed)"}
                except Exception as e:  # reported to the script, which fails with it
                    reply = {"error": f"{type(e).__name__}: {e}"}
                self.wfile.write(json.dumps(reply).encode("utf-8") + b"\n")

        self._server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        host, port = self._server.server_address[:2]
        self.env = {ASK_ENV: f"{host}:{port}", ASK_TOKEN_ENV: self.token,
                    PYTHON_ENV: sys.executable}

    def __enter__(self) -> "AskServer":
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        self._server.shutdown()
        self._server.server_close()


def main(argv: list[str] | None = None) -> int:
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
    args = parser.parse_args(argv)
    answer = ask_user(args.question, args.files, args.open)
    sys.stdout.write(json.dumps(answer.to_dict(), ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
