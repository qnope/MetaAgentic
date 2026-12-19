"""Runs the command line of a harness."""
from __future__ import annotations

import re
import shutil
import subprocess
from typing import Callable, Sequence

from ..working_directory import current_working_directory
from .base import ClientError

# A function running a command: (command, input=text for its stdin, timeout=seconds)
# -> the completed process.
Runner = Callable[..., "subprocess.CompletedProcess[str]"]

# Characters cmd.exe interprets in the arguments of a batch file (.cmd/.bat) it runs.
_UNSAFE_FOR_BATCH_FILE = re.compile(r'[\r\n"%!&|<>^]')
_BATCH_FILE_EXTENSIONS = (".cmd", ".bat")


def resolve_command(command: Sequence[str],
                    which: Callable[[str], str | None] = shutil.which) -> list[str]:
    """`command` with its executable looked up on PATH, so that a wrapper such as
    `cursor-agent.cmd` is found on Windows, not only an `.exe`.

    A batch file runs through cmd.exe, which would rewrite or cut some arguments (newlines,
    quotes, `%`, `&`...): those are refused with a clear error."""
    executable, *arguments = command
    executable_path = which(executable)
    if executable_path is None:
        # Left as it is: running it raises FileNotFoundError.
        return list(command)
    if executable_path.lower().endswith(_BATCH_FILE_EXTENSIONS):
        unsafe_arguments = [argument for argument in arguments
                            if _UNSAFE_FOR_BATCH_FILE.search(argument)]
        if unsafe_arguments:
            raise ClientError(
                f"{executable_path} is a batch file: cmd.exe cannot pass arguments holding "
                f"newlines, quotes or {'%!&|<>^'} unchanged ({unsafe_arguments[0][:60]!r}); "
                f"install the harness as an executable or pass `executable` pointing to one")
    return [executable_path, *arguments]


def run_command(command, input=None, timeout=None):
    """Runs `command`, giving it `input` on its standard input, and returns the completed
    process with what it printed.

    Harnesses speak UTF-8 on every system. Without an explicit encoding Python would use
    the one of the system (cp1252 on Windows), which garbles accents.

    The harness starts in the working directory of the run (`working_directory.py`): the
    worktree of its for-each element, if it has one."""
    return subprocess.run(
        resolve_command(command), input=input, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
        cwd=current_working_directory())
