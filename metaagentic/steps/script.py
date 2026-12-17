"""Step running a script."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

from ..ask_user import AskServer, Asker
from .base import OUTPUT_KEY, Data, Step, StepError
from .registry import register_step


#: Environment variable naming a JSON file with the step's context (see `ScriptStep`).
CONTEXT_ENV = "METAAGENTIC_CONTEXT"

#: The AgenticProject submodule's sources: a fallback when `agentic_project` is not installed.
_AGENTIC_PROJECT_SRC = Path(__file__).resolve().parents[2] / "vendor" / "AgenticProject" / "src"
#: The folder holding the `metaagentic` package: a fallback when it is not installed.
_METAAGENTIC_ROOT = Path(__file__).resolve().parents[2]

#: Runs before a Python script (`-c` code; the script itself is `sys.argv[1]`, compiled under
#: its own name so tracebacks show its line numbers): imports json, sys, `ask_user` and
#: AgenticProject, loads `context`, then runs the script in the same namespace.
_PYTHON_PRELUDE = f"""\
import json, os, sys
try:
    from metaagentic.ask_user import Answer, ask_user
except ImportError:
    sys.path.append({str(_METAAGENTIC_ROOT)!r})
    from metaagentic.ask_user import Answer, ask_user
try:
    import agentic_project
except ImportError:
    sys.path.append({str(_AGENTIC_PROJECT_SRC)!r})
    try:
        import agentic_project
    except ImportError:
        agentic_project = None
if agentic_project is not None:
    from agentic_project import *
with open(os.environ[{CONTEXT_ENV!r}], encoding="utf-8") as _f:
    context = json.load(_f)
del _f
_script = sys.argv.pop(1)
exec(compile(_script, "<script>", "exec"))
"""

#: What a Python script can use without importing it, for the designer chat and the MCP server.
SCRIPT_HELP = """Python scripts get, without importing them: `json`, `sys`, `os`, `ask_user`, the
AgenticProject library (`agentic_project`, and its names directly: `create_or_get_project`,
`Project`, `Task`, `DONE`, its errors) and `context`, a dict of what references read: `input`
(workflow input), `previous` (this step's input, also on stdin as JSON), each step id (its latest
output) and `history` ({step id: [outputs]}). A script prints its output: a JSON object (which
may set "transition") or plain text (becomes {"output": text}).
Asking the user (there is no human step: a script does it): `a = ask_user(question,
files=[paths shown with it], open_files=False)` asks the user (a browser page by default)
and returns an `Answer`:
`a.text`, `a.files` (pathlib.Path list: files the user attached, e.g. images), `a.images`,
`str(a)` (the text), `a.to_dict()` ({"output": text, "files": [str]}). The user answers one
line, or several between two lines \"\"\", and attaches files with a line @path or by
dragging and dropping them into the terminal; a line @clipboard attaches the copied
image (screenshot); @browser (or execute_workflow.py --ask browser) asks in a browser
page where images can be pasted and files dropped. Typical
step: a = ask_user(context["write_spec"]["output"] + "\\n\\nApprove? ok or remarks");
print(json.dumps({**a.to_dict(), "transition": "approved" if a.text == "ok" else "changes"}))
Other languages: "$METAAGENTIC_PYTHON" -m metaagentic.ask_user "question" [--file F] [--open]
prints that JSON.
AgenticProject (projects stored under AGENTIC_PROJECTS_PATH, default ~/AgenticProjects):
`p = create_or_get_project(name)`; `p.specification` (str or None), `p.spec_state`
("NotCreated", "Draft", "Approved"), `p.create_specification(markdown)` (fails if it exists),
`p.approve_specification()`; `t = p.create_task(content, depends_on=[indexes], name=None)`;
`p.tasks`, `p.available_tasks` (not Done, dependencies Done); a task has `index`, `name`,
`state`, `depends_on`, `content`, `is_done`, `change_state(state)` (not "Done"),
`mark_as_done()`.
Example: p = create_or_get_project(context["input"]["project"]); ts = p.available_tasks;
print(json.dumps({"transition": "task", "index": ts[0].index, "content": ts[0].content}
if ts else {"transition": "done"}))"""

_INTERPRETERS = {
    "python": [sys.executable, "-c", _PYTHON_PRELUDE],
    "bash": ["bash", "-c"],
    "sh": ["sh", "-c"],
    "powershell": ["powershell", "-NoProfile", "-Command"],
    "pwsh": ["pwsh", "-NoProfile", "-Command"],
}


@register_step
class ScriptStep(Step):
    """Runs inline script code. Stdin receives the input as JSON; stdout is the output:
    a JSON object is used as is, anything else becomes `{"output": <text>}`.

    The step's context (what references read: `input`, `previous`, step outputs, `history`)
    is written to a JSON file named by the `METAAGENTIC_CONTEXT` environment variable. A Python
    script gets it as `context`, with json, sys, os and AgenticProject already imported
    (`SCRIPT_HELP`).

    While it runs, the script can ask the user questions (`ask_user`, served by an
    `AskServer`; `ask` replaces `input` to read the answers, for tests)."""
    kind = "script"

    def __init__(self, id: str, script: str, language: str = "python",
                 timeout: float | None = None, runner: Callable | None = None,
                 ask: Callable[[str], str] | None = None):
        super().__init__(id)
        if language not in _INTERPRETERS:
            raise StepError(f"script step {id!r}: unknown language {language!r} "
                            f"(known: {', '.join(sorted(_INTERPRETERS))})")
        self.script, self.language, self.timeout = script, language, timeout
        self._runner = runner or subprocess.run
        #: Asks `ask_user` questions (the first one of this step shows the help).
        self.asker = Asker(ask or input)

    def options(self) -> dict:
        out = {"script": self.script, "language": self.language}
        if self.timeout is not None:
            out["timeout"] = self.timeout
        return out

    def run(self, input: Data, context: dict | None = None) -> Data:
        argv = _INTERPRETERS[self.language] + [self.script]
        context = context if context is not None else {"input": input, "previous": input}
        fd, path = tempfile.mkstemp(prefix="metaagentic-context-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(context, f, ensure_ascii=False, default=str)
            with AskServer(self.asker) as server:
                proc = self._runner(argv, input=json.dumps(input), capture_output=True,
                                    text=True, timeout=self.timeout,
                                    env={**os.environ, CONTEXT_ENV: path, **server.env})
        except FileNotFoundError as e:
            raise StepError(f"script step {self.id!r}: interpreter not found: {argv[0]}") from e
        except subprocess.TimeoutExpired as e:
            raise StepError(f"script step {self.id!r}: timed out after {self.timeout}s") from e
        finally:
            os.unlink(path)
        if proc.returncode != 0:
            raise StepError(f"script step {self.id!r}: exit code {proc.returncode}: "
                            f"{proc.stderr.strip()}")
        text = proc.stdout.strip()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        return parsed if isinstance(parsed, dict) else {OUTPUT_KEY: text}
