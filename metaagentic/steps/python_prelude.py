"""Code run before a Python script step.

It imports `json`, `os`, `sys`, `ask_user`, `ask_user_terminal`, `ask_questions` and
AgenticProject, loads `context`, then runs the script with all those names available. The script is compiled under the name
`<script>`, so error messages show its own line numbers.
"""
from __future__ import annotations

from pathlib import Path

# Environment variable naming the JSON file that holds the step's context.
CONTEXT_ENV = "METAAGENTIC_CONTEXT"

_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
# Used when the `metaagentic` package is not installed.
_METAAGENTIC_ROOT = _REPOSITORY_ROOT
# Used when the `agentic_project` package (the AgenticProject submodule) is not installed.
_AGENTIC_PROJECT_SOURCES = _REPOSITORY_ROOT / "vendor" / "AgenticProject" / "src"

# The script itself is the first command-line argument (`sys.argv[1]`).
PYTHON_PRELUDE = f"""\
import json, os, sys
try:
    from metaagentic.ask_user import Answer, Answers, ask_questions, ask_user, ask_user_terminal
except ImportError:
    sys.path.append({str(_METAAGENTIC_ROOT)!r})
    from metaagentic.ask_user import Answer, Answers, ask_questions, ask_user, ask_user_terminal
try:
    import agentic_project
except ImportError:
    sys.path.append({str(_AGENTIC_PROJECT_SOURCES)!r})
    try:
        import agentic_project
    except ImportError:
        agentic_project = None
if agentic_project is not None:
    from agentic_project import *
with open(os.environ[{CONTEXT_ENV!r}], encoding="utf-8") as _context_file:
    context = json.load(_context_file)
del _context_file
_script_code = sys.argv.pop(1)
exec(compile(_script_code, "<script>", "exec"))
"""
