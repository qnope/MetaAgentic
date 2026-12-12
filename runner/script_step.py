"""Script step: runs a bash, PowerShell or Python script; its exit code is the event.

`run_script(step, inputs, run, folder, item=None, output_fn=print, home=None)` runs `step` (`{id, name, language,
script, inputs, outputs, transitions}`) in `folder` and returns a `ScriptResult(event, outputs)`. Raises
`ScriptError` for an unknown marker, an exit code with no transition or a missing output.
In bash and PowerShell, `{{name}}` is replaced by the quoted value of an input, `run` or `item`; the script writes
its value outputs as a JSON object in the file of `MA_OUTPUTS`. In Python, `inputs` and `outputs` are dicts.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from collections import namedtuple
from pathlib import Path

_SERVER = Path(__file__).resolve().parent.parent / "mcp-servers" / "workflow"
if _SERVER.is_dir() and str(_SERVER) not in sys.path:
    sys.path.append(str(_SERVER))

import outputs as output_rules  # noqa: E402

_RUNNER = str(Path(__file__).resolve().parent / "execute_workflow.py")

ScriptResult = namedtuple("ScriptResult", "event outputs")

_MARKER = re.compile(r"\{\{\s*([^{}\s]+)\s*\}\}")

_PYTHON_WRAPPER = """\
import json, sys
inputs = json.load(open(sys.argv[1]))
outputs = {}
try:
    exec(compile(open(sys.argv[2]).read(), "<script>", "exec"), {"inputs": inputs, "outputs": outputs, "__name__": "__main__"})
finally:
    json.dump(outputs, open(sys.argv[3], "w"))
"""


class ScriptError(Exception):
    """The script step cannot run or ended in a way the run cannot follow."""


def run_script(step, inputs, run, folder, item=None, output_fn=print, home=None):
    values = {**inputs, "run": run, "item": _item_text(item)}
    with tempfile.TemporaryDirectory() as temp:
        out_file = os.path.join(temp, "outputs.json")
        command = _command(step, values, temp, out_file)
        env = {**os.environ, "MA_OUTPUTS": out_file, "METAAGENTIC_RUNNER": _RUNNER}
        code = _execute(command, folder, env, step["id"], output_fn)
        written = _read_outputs(step, out_file)
    event = str(code)
    if event not in [transition.get("event") for transition in step.get("transitions") or []]:
        raise ScriptError(f'the script step "{step["id"]}" ended with the exit code {code}, '
                          "which no transition of the step has")
    declared = step.get("outputs") or []
    absent = output_rules.missing(declared, written, run, folder, _item_text(item) or None, home)
    if absent:
        raise ScriptError(f'the script step "{step["id"]}" did not write its outputs: {", ".join(absent)}')
    return ScriptResult(event, written)


def _command(step, values, temp, out_file):
    language = step.get("language")
    script = step.get("script") or ""
    if language == "python":
        inputs_file, script_file, wrapper = (os.path.join(temp, name) for name in ("inputs.json", "script.py", "wrapper.py"))
        Path(inputs_file).write_text(json.dumps(values, default=str))
        Path(script_file).write_text(script)
        Path(wrapper).write_text(_PYTHON_WRAPPER)
        return [sys.executable, wrapper, inputs_file, script_file, out_file]
    quote = _quote_powershell if language == "powershell" else shlex.quote
    script = _fill(step, script, values, quote)
    if language == "powershell":
        return ["pwsh", "-NoProfile", "-Command", script]
    return ["bash", "-c", script]


def _fill(step, script, values, quote):
    def replace(match):
        name = match.group(1)
        if name not in values:
            raise ScriptError(f'the script step "{step["id"]}" has the marker {{{{{name}}}}}, which is neither an '
                              "input of the step, run nor item")
        value = values[name]
        return quote(value if isinstance(value, str) else json.dumps(value))

    return _MARKER.sub(replace, script)


def _quote_powershell(text):
    return "'" + text.replace("'", "''") + "'"


def _item_text(item):
    if isinstance(item, dict):
        item = item.get("id")
    return "" if item is None else str(item)


def _execute(command, folder, env, step_id, output_fn):
    with subprocess.Popen(command, cwd=folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace") as process:
        for line in process.stdout:
            output_fn(f"[{step_id}] {line.rstrip()}")
        return process.wait()


def _read_outputs(step, out_file):
    try:
        data = json.loads(Path(out_file).read_text())
    except FileNotFoundError:
        return {}
    except ValueError as error:
        raise ScriptError(f'the script step "{step["id"]}" wrote an invalid MA_OUTPUTS file: {error}') from None
    if not isinstance(data, dict):
        raise ScriptError(f'the script step "{step["id"]}" must write a JSON object in MA_OUTPUTS')
    values = {}
    try:
        for name, value in data.items():
            values = output_rules.record(values, step.get("outputs") or [], name, value)
    except output_rules.OutputError as error:
        raise ScriptError(f'the script step "{step["id"]}": {error}') from None
    return values
