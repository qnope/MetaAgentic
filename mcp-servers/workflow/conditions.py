"""The conditions of a workflow, proved by calling a Python tool or a built-in. Standard library only.

A condition is `function(arguments) op value`: a call of a tool of the workflow or of a built-in, a comparison
`==`, `!=`, `<`, `<=`, `>` or `>=`, and a value. A call alone, `function(arguments)`, is `function(arguments) ==
True`. The arguments and the value are Python literals: text, number, `True`, `False` or `None`; an argument may also
be the name `item`, the current item of the "for each". The text is parsed with `ast` and never run: only the tool is
called, through the `call` given by the caller, or the built-in, on the run data given by the caller.

The built-ins `ready(item)`, `output("state.name")` and `items(input, status)` are in builtins.py (see its docstring);
`RunData`, `ITEM`, `BuiltinError` and `BUILTINS` (their names) are imported from here.

API:
- `parse_call(text, functions=None)`: `(function, args)` of a call `function(arguments)`.
- `parse(text, functions=None)`: the `Condition` of the text.
- `evaluate(text, call, functions=None, run=None)`: `(holds, value)`, where `value = run.call(function, args)` for a
  built-in, with `run` a `RunData`, else `call(function, args)` with `item` replaced by the current item of `run`.
`functions`, when given, are the names of the known tools; the built-ins are always known. Each raises
`ConditionError` on another form, and `evaluate` on an error of a built-in.
"""
import ast
import importlib.util
import operator
import sys
from pathlib import Path
from typing import Any, NamedTuple


def _load_builtins():
    """builtins.py, loaded by its path: `import builtins` gives the module of the Python built-ins."""
    spec = importlib.util.spec_from_file_location("workflow_builtins", Path(__file__).with_name("builtins.py"))
    module = sys.modules.get(spec.name)
    if module is None:
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return module


_builtins = _load_builtins()
BUILTINS = _builtins.NAMES
ITEM = _builtins.ITEM
BuiltinError = _builtins.BuiltinError
RunData = _builtins.RunData

FORM = "function(arguments) op value, or function(arguments)"
CALL_FORM = "function(arguments)"

OPERATORS = {
    ast.Eq: ("==", operator.eq),
    ast.NotEq: ("!=", operator.ne),
    ast.Lt: ("<", operator.lt),
    ast.LtE: ("<=", operator.le),
    ast.Gt: (">", operator.gt),
    ast.GtE: (">=", operator.ge),
}
SYMBOLS = {symbol: compare for symbol, compare in OPERATORS.values()}
LITERAL_TYPES = (str, int, float, bool, type(None))


class ConditionError(ValueError):
    """A text that is not of the allowed form, or a comparison that cannot be made."""


class Condition(NamedTuple):
    function: str
    args: list
    op: str
    value: Any


def parse_call(text, functions=None):
    """`(function, args)` of the call `function(arguments)` in `text`."""
    return _call(_expression(text, CALL_FORM), text, functions, CALL_FORM)


def parse(text, functions=None):
    """The `Condition` of `text`, of the form `function(arguments) op value`, or `function(arguments)` alone for
    `function(arguments) == True`."""
    node = _expression(text, FORM)
    if isinstance(node, ast.Call):
        return Condition(*_call(node, text, functions, FORM), "==", True)
    if not (isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in OPERATORS):
        raise _wrong(text, FORM, "it is not one comparison of a call with a value")
    function, args = _call(node.left, text, functions, FORM)
    value = _literal(node.comparators[0], text, FORM)
    return Condition(function, args, OPERATORS[type(node.ops[0])][0], value)


def evaluate(text, call, functions=None, run=None):
    """`(holds, value)`: the value returned by the built-in on `run` or by `call(function, args)`, and whether the
    comparison holds."""
    condition = parse(text, functions)
    value = _value(condition, call, run)
    try:
        holds = bool(SYMBOLS[condition.op](value, condition.value))
    except TypeError as error:
        raise ConditionError(f'cannot compare the value {value!r} of "{text}": {error}') from error
    return holds, value


def _value(condition, call, run):
    uses_run = condition.function in BUILTINS or ITEM in condition.args
    if uses_run and run is None:
        raise ConditionError(f'"{condition.function}" needs the data of a run, and none is given')
    try:
        if condition.function in BUILTINS:
            return run.call(condition.function, condition.args)
        args = [run.current_item() if arg is ITEM else arg for arg in condition.args]
    except BuiltinError as error:
        raise ConditionError(str(error)) from error
    return call(condition.function, args)


def _expression(text, form):
    try:
        return ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError) as error:
        raise _wrong(text, form, "it is not an expression") from error


def _call(node, text, functions, form):
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)) or node.keywords:
        raise _wrong(text, form, "it does not start with a call of a function by its name")
    function = node.func.id
    if functions is not None and function not in functions and function not in BUILTINS:
        raise _wrong(text, form, f'"{function}" is not a tool of the workflow')
    return function, [ITEM if _is_item(arg) else _literal(arg, text, form) for arg in node.args]


def _is_item(node):
    return isinstance(node, ast.Name) and node.id == "item"


def _literal(node, text, form):
    """The value of a literal text, number, True, False or None, negative numbers included."""
    try:
        value = ast.literal_eval(node)
    except ValueError as error:
        raise _wrong(text, form, "an argument or the value is not a literal") from error
    if not isinstance(value, LITERAL_TYPES):
        raise _wrong(text, form, "an argument or the value is not a text, a number, True, False or None")
    return value


def _wrong(text, form, reason):
    return ConditionError(f'"{text}" is not of the form {form}: {reason}')
