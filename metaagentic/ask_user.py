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
import re
import secrets
import shlex
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import urlparse
from urllib.request import url2pathname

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
#: Answer line attaching the image of the system clipboard (a screenshot, ...).
CLIPBOARD = FILE_PREFIX + "clipboard"
#: Environment variable choosing where questions are asked: "browser" (default: a page where
#: images can be pasted and files dropped, `ask_browser.py`) or "terminal" (e.g. over SSH).
ASK_MODE_ENV = "METAAGENTIC_ASK_MODE"
ASK_MODES = ("browser", "terminal")
DEFAULT_ASK_MODE = "browser"
#: Answer line (in the terminal) moving the question to a browser page.
BROWSER = FILE_PREFIX + "browser"
#: Environment variable naming the file the clipboard image is written to (macOS, Windows).
_CLIPBOARD_FILE_ENV = "METAAGENTIC_CLIPBOARD_FILE"
#: Reminder shown the first time a script step asks.
ASK_HELP = (f"(answer on one line; {MULTILINE} alone to type several lines, ended by "
            f"{MULTILINE}; a line {FILE_PREFIX}path, or files dragged and dropped here, attaches "
            f"files, {CLIPBOARD} the copied image (screenshot); {BROWSER} to answer in a "
            f"browser window (paste images, drop files); {FILE_PREFIX}{FILE_PREFIX} for a "
            f"literal {FILE_PREFIX})")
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
                 opener: Callable[[str], None] = open_file,
                 paste: Callable[[], str | None] | None = None,
                 browser: Callable[[str, list[str]], tuple[str, list[str]]] | None = None,
                 mode: str | None = None):
        self._ask, self._open, self._paste = ask, opener, paste
        #: Asks in a browser page (`ask_browser.ask_in_browser` by default).
        self._browser = browser
        #: "terminal" or "browser"; None: `ASK_MODE_ENV`, else `DEFAULT_ASK_MODE`.
        self.mode = mode
        self._hinted = False

    def browser(self, question: str, files: list[str]) -> tuple[str, list[str]]:
        if self._browser:
            return self._browser(question, list(files))
        from .ask_browser import ask_in_browser
        return ask_in_browser(question, list(files),
                              announce=lambda line: print(line, file=sys.stderr, flush=True))

    def ask(self, question: str, files: list[str] = (), open_files: bool = False) -> Answer:
        mode = self.mode or os.environ.get(ASK_MODE_ENV) or DEFAULT_ASK_MODE
        if mode not in ASK_MODES:
            raise ValueError(f"unknown ask mode {mode!r} (expected one of {', '.join(ASK_MODES)})")
        with TERMINAL:
            if mode == "browser":
                print(question, file=sys.stderr, flush=True)
                text, paths = self.browser(question, files)
                return Answer(text, [Path(p) for p in paths])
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
            text, paths = read_answer(self._ask, prompt, self._paste,
                                      lambda: self.browser(question, files))
        return Answer(text, [Path(p) for p in paths])


def read_answer(ask: Callable[[str], str], prompt: str,
                paste: Callable[[], str | None] | None = None,
                browser: Callable[[], tuple[str, list[str]]] | None = None
                ) -> tuple[str, list[str]]:
    """Asks with `ask(prompt)` until the answer is valid; returns `(text, files)`.

    `MULTILINE` alone starts a multi-line answer, ended by that line again. A line `@path`
    (alone or in a multi-line answer; relative to the current directory, `~` expanded)
    attaches that file: its absolute path goes to `files`, the other lines make the text.
    A line holding only absolute paths of existing files, as a terminal pastes them when
    files are dragged and dropped into it (quoted or with `\\ ` escapes, `file://` URIs),
    attaches them too, without `@`. A line `@clipboard` attaches the image of the system
    clipboard, saved to a temporary PNG file by `paste` (`clipboard_image` by default).
    The answer `@browser` asks `browser()` instead (a browser page). `@@text` is the
    literal `@text`; a missing file or an empty clipboard asks again."""
    paste = paste or clipboard_image
    while True:
        answer = ask(prompt)
        if browser and answer.strip() == BROWSER:
            return browser()
        lines = _read_lines(ask) if answer.strip() == MULTILINE else [answer]
        text, files, error = [], [], None
        for line in lines:
            if line.startswith(FILE_PREFIX + FILE_PREFIX):
                text.append(line[1:])
            elif line.strip() == CLIPBOARD:
                image = paste()
                if not image:
                    error = "no image in the clipboard (copy one, e.g. take a screenshot)"
                    break
                files.append(image)
            elif line.startswith(FILE_PREFIX):
                rest = line[1:].strip()
                paths = dropped_paths(rest, absolute=False) or [_full_path(rest)]
                missing = [p for p in paths if not os.path.isfile(p)]
                if missing:
                    error = f"cannot read {missing[0]!r}: {os.strerror(errno.ENOENT)}"
                    break
                files += paths
            else:
                paths = dropped_paths(line)
                if paths:
                    files += paths
                else:
                    text.append(line)
        if error is None:
            return "\n".join(text), list(dict.fromkeys(files))
        prompt = (f"{error}. Answer again "
                  f"({FILE_PREFIX}{FILE_PREFIX} for a literal {FILE_PREFIX})\n> ")


def clipboard_image(run: Callable = subprocess.run) -> str | None:
    """Saves the image of the system clipboard to a new PNG file in the temporary folder
    (`metaagentic-clipboard/`, kept for the steps that follow) and returns its path; None
    when the clipboard holds no image or cannot be read. macOS: `osascript`; Windows:
    PowerShell (System.Windows.Forms); Linux: `wl-paste` (Wayland) or `xclip` (X11)."""
    folder = os.path.join(tempfile.gettempdir(), "metaagentic-clipboard")
    os.makedirs(folder, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix=time.strftime("clipboard-%Y%m%d-%H%M%S-"),
                                suffix=".png", dir=folder)
    os.close(fd)
    env = {**os.environ, _CLIPBOARD_FILE_ENV: path}
    if sys.platform == "darwin":
        commands = [["osascript",
                     "-e", f'set f to open for access (POSIX file (system attribute '
                           f'"{_CLIPBOARD_FILE_ENV}")) with write permission',
                     "-e", "try", "-e", "write (the clipboard as «class PNGf») to f",
                     "-e", "on error", "-e", "close access f", "-e", 'error "no image"',
                     "-e", "end try", "-e", "close access f"]]
    elif sys.platform == "win32":
        commands = [["powershell", "-NoProfile", "-STA", "-Command",
                     "Add-Type -AssemblyName System.Windows.Forms, System.Drawing; "
                     "$i = [System.Windows.Forms.Clipboard]::GetImage(); "
                     "if ($i -eq $null) { exit 1 }; "
                     f"$i.Save($env:{_CLIPBOARD_FILE_ENV}, "
                     "[System.Drawing.Imaging.ImageFormat]::Png)"]]
    else:
        wayland = [["wl-paste", "--no-newline", "--type", "image/png"]]
        x11 = [["xclip", "-selection", "clipboard", "-t", "image/png", "-o"]]
        commands = wayland + x11 if os.environ.get("WAYLAND_DISPLAY") else x11 + wayland
    for command in commands:
        to_stdout = sys.platform not in ("darwin", "win32")
        try:
            proc = run(command, capture_output=True, env=env, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode != 0:
            continue
        if to_stdout:
            if not proc.stdout:
                continue
            with open(path, "wb") as f:
                f.write(proc.stdout)
        if os.path.getsize(path) > 0:
            return path
    os.unlink(path)
    return None


def _full_path(path: str) -> str:
    return os.path.abspath(os.path.expanduser(path))


def dropped_paths(line: str, absolute: bool = True) -> list[str]:
    """The files named by `line` as a terminal pastes dropped files: paths separated by
    spaces, quoted ('...' or "...") or with backslash-escaped spaces (not on Windows, where
    backslash separates folders), or `file://` URIs. Empty unless every one is an existing
    file (and, with `absolute`, written as an absolute path: plain text is never taken for
    a file of the current directory)."""
    line = line.strip()
    if not line:
        return []
    if sys.platform == "win32":
        tokens = [t.strip('"') for t in re.findall(r'"[^"]+"|\S+', line)]
    else:
        try:
            tokens = shlex.split(line)
        except ValueError:
            return []
    paths = []
    for token in tokens:
        if token.startswith("file://"):
            token = url2pathname(urlparse(token).path)
        token = os.path.expanduser(token)
        if absolute and not os.path.isabs(token):
            return []
        paths.append(os.path.abspath(token))
    return paths if all(os.path.isfile(p) for p in paths) else []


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
