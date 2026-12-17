"""Transition conditions: small expressions over step outputs.

A step can attach a condition to each of its transition labels:
`"conditions": {"approved": "review.score >= 7 and not review.blockers"}`.

Names are the same references as in prompts (`template.py`), written without braces: step
ids, `input`, `previous`, `history.<step id>`, followed by `.key` or `[index]`.

Allowed: literals (numbers, strings, lists, `true`/`false`/`null` or their Python
spellings), comparisons (`== != < <= > >= in`, `not in`), `and`/`or`/`not`, arithmetic
(`+ - * / %`) and `len(x)`. Nothing else is evaluated, so a condition cannot run arbitrary
code.
"""
from __future__ import annotations

import ast
import operator
from typing import Any

from .base import StepError
from .template import HISTORY_REF, Context, TemplateError, lookup


def _is_in(item: Any, container: Any) -> bool:
    return item in container


def _is_not_in(item: Any, container: Any) -> bool:
    return item not in container


_CONSTANTS = {"true": True, "false": False, "null": None}
_FUNCTIONS = {"len": len}
_COMPARISON_OPERATORS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne,
    ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge,
    ast.In: _is_in, ast.NotIn: _is_not_in,
}
_ARITHMETIC_OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod,
}
_ALLOWED_NODE_TYPES = (
    ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub,
    ast.Compare, ast.BinOp, ast.Constant, ast.Name, ast.Attribute, ast.List, ast.Tuple,
    ast.Load, *_COMPARISON_OPERATORS, *_ARITHMETIC_OPERATORS,
)


class ConditionError(StepError):
    """Raised when a condition is invalid or cannot be evaluated."""


def parse(expression: str) -> ast.Expression:
    """Parses `expression` into a syntax tree and checks it only uses what is allowed
    (raises `ConditionError` otherwise)."""
    try:
        syntax_tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as error:
        raise ConditionError(f"invalid condition {expression!r}: {error.msg}") from None
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Call):
            if not _is_allowed_call(node):
                raise ConditionError(f"condition {expression!r}: only len(x) can be called")
        elif isinstance(node, ast.Subscript):
            if not isinstance(node.slice, ast.Constant):
                raise ConditionError(f"condition {expression!r}: indexes must be literals")
        elif not isinstance(node, _ALLOWED_NODE_TYPES):
            raise ConditionError(f"condition {expression!r}: "
                                 f"{type(node).__name__} is not allowed")
    return syntax_tree


def _is_allowed_call(node: ast.Call) -> bool:
    """Whether `node` is a call of a known function with one plain argument: `len(x)`."""
    calls_known_function = isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS
    return calls_known_function and len(node.args) == 1 and not node.keywords


def _reference_path(node: ast.AST) -> str | None:
    """The dotted path (`name.key.0`) of a node written `name.key[0]`, or None when the
    node is not such a reference."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        last_key = node.attr
    elif isinstance(node, ast.Subscript):
        last_key = node.slice.value
    else:
        return None
    path_before = _reference_path(node.value)
    if not path_before:
        return path_before
    return f"{path_before}.{last_key}"


def _is_history_of_a_step(node: ast.AST) -> bool:
    """Whether `node` is `history.<step id>`."""
    return (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == HISTORY_REF)


def references(expression: str) -> set[str]:
    """Names (step ids, `input`, `previous`, `history`) referenced by `expression`. For
    `history.x`, the step id `x` is also one of them."""
    names = set()
    for node in ast.walk(parse(expression)):
        if isinstance(node, ast.Name):
            if node.id not in _CONSTANTS and node.id not in _FUNCTIONS:
                names.add(node.id)
        elif _is_history_of_a_step(node):
            names.add(node.attr)
    return names


def rename(expression: str, old: str, new: str) -> str:
    """`expression` with its references to `old` pointing to `new`."""
    syntax_tree = parse(expression)
    has_changed = False
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Name):
            if node.id == old:
                node.id = new
                has_changed = True
        elif _is_history_of_a_step(node) and node.attr == old:
            node.attr = new
            has_changed = True
    return ast.unparse(syntax_tree) if has_changed else expression


def evaluate(expression: str, context: Context) -> bool:
    """Whether `expression` is true in `context` (raises `ConditionError` on failure)."""
    return bool(value(expression, context))


def value(expression: str, context: Context) -> Any:
    """The value of `expression` in `context` (raises `ConditionError` on failure)."""
    syntax_tree = parse(expression)
    try:
        return _node_value(syntax_tree, expression, context)
    except (TemplateError, TypeError, ValueError, ZeroDivisionError) as error:
        raise ConditionError(f"condition {expression!r}: {error}") from None


def _node_value(node: ast.AST, expression: str, context: Context) -> Any:
    """The value of one node of the syntax tree of `expression`."""
    def value_of(inner_node: ast.AST) -> Any:
        return _node_value(inner_node, expression, context)

    if isinstance(node, ast.Expression):
        return value_of(node.body)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)):
        path = _reference_path(node)
        if path is None:
            raise ConditionError(f"condition {expression!r}: unsupported reference")
        return lookup(path, context)
    if isinstance(node, (ast.List, ast.Tuple)):
        return [value_of(element) for element in node.elts]
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return all(value_of(operand) for operand in node.values)
        return any(value_of(operand) for operand in node.values)
    if isinstance(node, ast.UnaryOp):
        operand_value = value_of(node.operand)
        if isinstance(node.op, ast.Not):
            return not operand_value
        return -operand_value
    if isinstance(node, ast.BinOp):
        compute = _ARITHMETIC_OPERATORS[type(node.op)]
        return compute(value_of(node.left), value_of(node.right))
    if isinstance(node, ast.Compare):
        return _comparison_holds(node, value_of)
    if isinstance(node, ast.Call):
        function = _FUNCTIONS[node.func.id]
        return function(value_of(node.args[0]))
    raise ConditionError(f"condition {expression!r}: {type(node).__name__} is not allowed")


def _comparison_holds(node: ast.Compare, value_of) -> bool:
    """Whether a comparison is true. A chain such as `1 < x < 5` compares each value with
    the next one and stops at the first comparison that is false."""
    left_value = value_of(node.left)
    for operator_node, right_node in zip(node.ops, node.comparators):
        right_value = value_of(right_node)
        compare = _COMPARISON_OPERATORS[type(operator_node)]
        if not compare(left_value, right_value):
            return False
        left_value = right_value
    return True
