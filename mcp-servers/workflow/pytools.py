"""The Python tools of a workflow: the public functions of its tools file, as MCP tools.

The tools file of a workflow is `<workflow file minus .json>.py`. Each function defined in that module (not
imported) whose name does not start with `_` is a tool: its name, its docstring as description, and an input
schema with one property per parameter, the parameters without a default required.

API:
- `load_tools(path)`: the tools of the file at `path`, in file order; none when the file does not exist.
- `call_tool(tool, arguments)`: the return value of the function as JSON text; raises `ToolCallError` with the
  message of an exception raised by the function.
"""
import importlib.util
import inspect
import json
import sys
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}


class ToolCallError(Exception):
    """A tool whose function raised an exception: its message is the message of the exception."""


@dataclass
class PyTool:
    name: str
    description: str
    input_schema: dict
    fn: Callable


def load_tools(path):
    """The tools of the tools file at `path`, in file order: none when the file does not exist."""
    path = Path(path)
    if not path.is_file():
        return []
    module = _load_module(path)
    functions = [value for name, value in vars(module).items()
                 if inspect.isfunction(value) and value.__module__ == module.__name__ and not name.startswith("_")]
    functions.sort(key=lambda fn: fn.__code__.co_firstlineno)
    return [PyTool(fn.__name__, inspect.getdoc(fn) or "", _input_schema(fn), fn) for fn in functions]


def call_tool(tool, arguments):
    """Calls the function of `tool` with `arguments`: its return value as JSON text."""
    try:
        value = tool.fn(**(arguments or {}))
    except Exception as error:  # Any error of the user's function becomes a tool error.
        raise ToolCallError(str(error) or type(error).__name__) from error
    return json.dumps(value, default=str)


def _load_module(path):
    name = f"workflow_tools_{path.stem.replace('-', '_')}"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # Lets the file use dataclasses and other module lookups.
    spec.loader.exec_module(module)
    return module


def _input_schema(fn):
    hints = typing.get_type_hints(fn)
    properties, required = {}, []
    for name, parameter in inspect.signature(fn).parameters.items():
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            continue
        properties[name] = _property(hints.get(name))
        if parameter.default is parameter.empty:
            required.append(name)
    return {"type": "object", "properties": properties, "required": required}


def _property(annotation):
    """The JSON schema of a parameter: its JSON type when the annotation is a known type, else any value."""
    json_type = JSON_TYPES.get(typing.get_origin(annotation) or annotation)
    return {"type": json_type} if json_type else {}
