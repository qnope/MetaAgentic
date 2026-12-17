"""Tells whether a process of this computer is still running."""
from __future__ import annotations

import os
import sys

# Windows: the access right needed to ask for the exit code of a process
# (PROCESS_QUERY_LIMITED_INFORMATION), and the exit code of a process that still runs.
_WINDOWS_QUERY_LIMITED_INFORMATION = 0x1000
_WINDOWS_STILL_ACTIVE = 259


def pid_alive(pid) -> bool:
    """Whether the process number `pid` still runs."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":
        return _windows_pid_alive(pid)
    try:
        # Signal 0 sends nothing: it only checks that the process exists.
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # The process exists but belongs to another user.
        return True
    except OSError:
        return False
    return True


def _windows_pid_alive(pid: int) -> bool:
    """On Windows `os.kill` would end the process, so the system is asked directly."""
    import ctypes
    kernel = ctypes.windll.kernel32
    process_handle = kernel.OpenProcess(_WINDOWS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process_handle:
        return False
    try:
        exit_code = ctypes.c_ulong()
        was_read = kernel.GetExitCodeProcess(process_handle, ctypes.byref(exit_code))
        return bool(was_read) and exit_code.value == _WINDOWS_STILL_ACTIVE
    finally:
        kernel.CloseHandle(process_handle)
