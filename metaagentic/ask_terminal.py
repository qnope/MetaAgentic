"""Reads the answer to an `ask_user` question typed in the terminal.

Standard library only: this module is imported by every Python script step.
"""
from __future__ import annotations

import errno
import os
import re
import shlex
import sys
from typing import Callable
from urllib.parse import urlparse
from urllib.request import url2pathname

from .desktop import clipboard_image

# A line holding only this starts an answer of several lines, and ends it.
MULTILINE = '"""'
# Start of an answer line attaching a file (`@@` gives a literal `@`).
FILE_PREFIX = "@"
# Answer line attaching the image of the system clipboard (a screenshot...).
CLIPBOARD = FILE_PREFIX + "clipboard"
# Answer line moving the question to a browser page.
BROWSER = FILE_PREFIX + "browser"
# Reminder shown the first time a script step asks a question.
ASK_HELP = (f"(answer on one line; {MULTILINE} alone to type several lines, ended by "
            f"{MULTILINE}; a line {FILE_PREFIX}path, or files dragged and dropped here, attaches "
            f"files, {CLIPBOARD} the copied image (screenshot); {BROWSER} to answer in a "
            f"browser window (paste images, drop files); {FILE_PREFIX}{FILE_PREFIX} for a "
            f"literal {FILE_PREFIX})")
PROMPT_OF_NEXT_LINES = "... "


class InvalidAnswer(Exception):
    """The answer cannot be used (missing file, no image in the clipboard): the message
    says why, and the question is asked again."""


def read_answer(ask: Callable[[str], str], prompt: str,
                paste: Callable[[], str | None] | None = None,
                browser: Callable[[], tuple[str, list[str]]] | None = None
                ) -> tuple[str, list[str]]:
    """Asks with `ask(prompt)` until the answer is valid, then returns (text, files).

    What the user can type:
    - one line: the text of the answer;
    - `\"\"\"` alone: starts an answer of several lines, ended by `\"\"\"` again;
    - a line `@path`: attaches that file (relative to the current directory, `~`
      expanded). Its absolute path goes to `files`, the other lines make the text;
    - a line holding only absolute paths of existing files, as a terminal writes them when
      files are dragged and dropped into it: attaches them too, without `@`;
    - a line `@clipboard`: attaches the image of the system clipboard, saved to a PNG file
      by `paste` (`clipboard_image` by default);
    - `@browser`: the question is asked by `browser()` instead (a browser page);
    - `@@text`: the literal text `@text`.
    A missing file or a clipboard without image asks again."""
    paste = paste or clipboard_image
    while True:
        first_line = ask(prompt)
        if browser and first_line.strip() == BROWSER:
            return browser()
        if first_line.strip() == MULTILINE:
            lines = _read_lines_until_end_marker(ask)
        else:
            lines = [first_line]
        try:
            return _text_and_files_of(lines, paste)
        except InvalidAnswer as problem:
            prompt = (f"{problem}. Answer again "
                      f"({FILE_PREFIX}{FILE_PREFIX} for a literal {FILE_PREFIX})\n> ")


def _read_lines_until_end_marker(ask: Callable[[str], str]) -> list[str]:
    lines = []
    while True:
        try:
            line = ask(PROMPT_OF_NEXT_LINES)
        except EOFError:
            break
        if line.strip() == MULTILINE:
            break
        lines.append(line)
    return lines


def _text_and_files_of(lines: list[str], paste: Callable[[], str | None]
                       ) -> tuple[str, list[str]]:
    """(text, attached files without duplicates) of the lines of an answer."""
    text_lines: list[str] = []
    files: list[str] = []
    for line in lines:
        if line.startswith(FILE_PREFIX + FILE_PREFIX):
            text_lines.append(line[len(FILE_PREFIX):])
        elif line.strip() == CLIPBOARD:
            image_path = paste()
            if not image_path:
                raise InvalidAnswer(
                    "no image in the clipboard (copy one, e.g. take a screenshot)")
            files.append(image_path)
        elif line.startswith(FILE_PREFIX):
            files.extend(_files_named_after_prefix(line[len(FILE_PREFIX):].strip()))
        else:
            dropped_files = dropped_paths(line)
            if dropped_files:
                files.extend(dropped_files)
            else:
                text_lines.append(line)
    files_without_duplicates = list(dict.fromkeys(files))
    return "\n".join(text_lines), files_without_duplicates


def _files_named_after_prefix(written_paths: str) -> list[str]:
    """The files named by what follows `@` on a line: several dropped files, or one path."""
    paths = dropped_paths(written_paths, absolute=False) or [_absolute_path(written_paths)]
    for path in paths:
        if not os.path.isfile(path):
            raise InvalidAnswer(f"cannot read {path!r}: {os.strerror(errno.ENOENT)}")
    return paths


def _absolute_path(path: str) -> str:
    return os.path.abspath(os.path.expanduser(path))


def dropped_paths(line: str, absolute: bool = True) -> list[str]:
    """The files named by `line`, written as a terminal writes files dropped into it.

    Paths are separated by spaces. A path holding spaces is quoted ('...' or "...") or has
    its spaces escaped with a backslash (not on Windows, where the backslash separates
    folders). `file://` addresses are accepted too.

    Returns an empty list unless every path is an existing file. With `absolute`, every
    path must also be written as an absolute path, so that plain text is never taken for a
    file of the current directory."""
    line = line.strip()
    if not line:
        return []
    written_paths = _split_written_paths(line)
    if written_paths is None:
        return []
    paths = []
    for written_path in written_paths:
        if written_path.startswith("file://"):
            written_path = url2pathname(urlparse(written_path).path)
        written_path = os.path.expanduser(written_path)
        if absolute and not os.path.isabs(written_path):
            return []
        paths.append(os.path.abspath(written_path))
    if all(os.path.isfile(path) for path in paths):
        return paths
    return []


def _split_written_paths(line: str) -> list[str] | None:
    """The paths written on `line`, without their quotes; None when the quotes of the line
    do not match."""
    if sys.platform == "win32":
        quoted_or_plain_words = re.findall(r'"[^"]+"|\S+', line)
        return [word.strip('"') for word in quoted_or_plain_words]
    try:
        return shlex.split(line)
    except ValueError:
        return None
