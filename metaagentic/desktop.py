"""Things done with the user's desktop: opening a file, reading the clipboard image.

Standard library only: this module is imported by every Python script step.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from typing import Callable

# Environment variable naming the file the clipboard image is written to (macOS, Windows).
CLIPBOARD_FILE_ENV = "METAAGENTIC_CLIPBOARD_FILE"
CLIPBOARD_FOLDER_NAME = "metaagentic-clipboard"
SECONDS_TO_READ_CLIPBOARD = 30

MACOS_CLIPBOARD_COMMAND = [
    "osascript",
    "-e", f'set f to open for access (POSIX file (system attribute '
          f'"{CLIPBOARD_FILE_ENV}")) with write permission',
    "-e", "try",
    "-e", "write (the clipboard as «class PNGf») to f",
    "-e", "on error",
    "-e", "close access f",
    "-e", 'error "no image"',
    "-e", "end try",
    "-e", "close access f",
]
WINDOWS_CLIPBOARD_COMMAND = [
    "powershell", "-NoProfile", "-STA", "-Command",
    "Add-Type -AssemblyName System.Windows.Forms, System.Drawing; "
    "$i = [System.Windows.Forms.Clipboard]::GetImage(); "
    "if ($i -eq $null) { exit 1 }; "
    f"$i.Save($env:{CLIPBOARD_FILE_ENV}, "
    "[System.Drawing.Imaging.ImageFormat]::Png)",
]
WAYLAND_CLIPBOARD_COMMAND = ["wl-paste", "--no-newline", "--type", "image/png"]
X11_CLIPBOARD_COMMAND = ["xclip", "-selection", "clipboard", "-t", "image/png", "-o"]


def open_file(path: str) -> None:
    """Opens `path` with the default application of the system, without waiting for it."""
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
        return
    program = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([program, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def clipboard_image(run: Callable = subprocess.run) -> str | None:
    """Saves the image of the system clipboard (e.g. a screenshot) to a new PNG file and
    returns its path. Returns None when the clipboard holds no image or cannot be read.

    The file is in the folder `metaagentic-clipboard` of the temporary folder and is kept,
    for the steps that follow. The image is read with `osascript` on macOS, PowerShell on
    Windows, `wl-paste` (Wayland) or `xclip` (X11) on Linux."""
    image_path = _new_clipboard_file()
    environment = dict(os.environ)
    environment[CLIPBOARD_FILE_ENV] = image_path
    # On macOS and Windows the command writes the file itself. On Linux it prints the
    # image, which is then written to the file here.
    command_prints_the_image = sys.platform not in ("darwin", "win32")
    for command in _clipboard_commands():
        try:
            process = run(command, capture_output=True, env=environment,
                          timeout=SECONDS_TO_READ_CLIPBOARD)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if process.returncode != 0:
            continue
        if command_prints_the_image:
            if not process.stdout:
                continue
            with open(image_path, "wb") as image_file:
                image_file.write(process.stdout)
        if os.path.getsize(image_path) > 0:
            return image_path
    os.unlink(image_path)
    return None


def _new_clipboard_file() -> str:
    """Creates an empty PNG file named after the current time and returns its path."""
    folder = os.path.join(tempfile.gettempdir(), CLIPBOARD_FOLDER_NAME)
    os.makedirs(folder, exist_ok=True)
    file_descriptor, path = tempfile.mkstemp(
        prefix=time.strftime("clipboard-%Y%m%d-%H%M%S-"), suffix=".png", dir=folder)
    os.close(file_descriptor)
    return path


def _clipboard_commands() -> list[list[str]]:
    """The commands to try, in order, to read the clipboard image on this system."""
    if sys.platform == "darwin":
        return [MACOS_CLIPBOARD_COMMAND]
    if sys.platform == "win32":
        return [WINDOWS_CLIPBOARD_COMMAND]
    if os.environ.get("WAYLAND_DISPLAY"):
        return [WAYLAND_CLIPBOARD_COMMAND, X11_CLIPBOARD_COMMAND]
    return [X11_CLIPBOARD_COMMAND, WAYLAND_CLIPBOARD_COMMAND]
