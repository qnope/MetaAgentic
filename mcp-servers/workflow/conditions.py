"""The conditions of a workflow, proved by calling a Python tool. Standard library only.

A condition is `function(arguments) op value`: a call of a tool of the workflow, a comparison `==`, `!=`, `<`,
`<=`, `>` or `>=`, and a value. The arguments and the value are Python literals: text, number, `True`, `False` or
`None`. The text is parsed with `ast` and never run: only the tool is called, through the `call` given by the caller.

API:
- `parse_call(text, functions=None)`: `(function, args)` of a call `function(arguments)`.
- `parse(text, functions=None)`: the `Condition` of the text.
- `evaluate(text, call, functions=None)`: `(holds, value)`, where `value = call(function, args)`.
`functions`, when given, are the names of the known tools. Each raises `ConditionError` on another form.
"""
import ast
import operator
from typing import Any, NamedTuple

FORM = "function(arguments) op value"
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
    """The `Condition` of `text`, of the form `function(arguments) op value`."""
    node = _expression(text, FORM)
    if not (isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in OPERATORS):
        raise _wrong(text, FORM, "it is not one comparison of a call with a value")
    function, args = _call(node.left, text, functions, FORM)
    value = _literal(node.comparators[0], text, FORM)
    return Condition(function, args, OPERATORS[type(node.ops[0])][0], value)


def evaluate(text, call, functions=None):
    """`(holds, value)`: the value returned by `call(function, args)`, and whether the comparison holds."""
    condition = parse(text, functions)
    value = call(condition.function, condition.args)
    try:
        holds = bool(SYMBOLS[condition.op](value, condition.value))
    except TypeError as error:
        raise ConditionError(f'cannot compare the value {value!r} of "{text}": {error}') from error
    return holds, value


def _expression(text, form):
    try:
        return ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError) as error:
        raise _wrong(text, form, "it is not an expression") from error


def _call(node, text, functions, form):
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)) or node.keywords:
        raise _wrong(text, form, "it does not start with a call of a function by its name")
    function = node.func.id
    if functions is not None and function not in functions:
        raise _wrong(text, form, f'"{function}" is not a tool of the workflow')
    return function, [_literal(arg, text, form) for arg in node.args]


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
