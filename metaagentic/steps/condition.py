"""Transition conditions: small boolean expressions over step outputs.

A step can attach a condition to each of its transition labels
(`"conditions": {"approved": "review.score >= 7 and not review.blockers"}`). Names are the same
references as in prompts (`template.py`): step ids, `input`, `previous`, `history.<step id>`
(e.g. `len(history.answer) >= 5`), followed by `.key` or
`[index]`. Allowed: literals (numbers, strings, `true`/`false`/`null` or their Python
spellings, lists), comparisons (`== != < <= > >= in`, `not in`), `and`/`or`/`not`,
arithmetic (`+ - * / %`) and `len(x)`. Nothing else is evaluated (no calls, no attributes of
Python objects), so a condition cannot run arbitrary code.
"""
from __future__ import annotations

import ast
import operator
from typing import Any

from .base import StepError
from .template import HISTORY_REF, Context, TemplateError, lookup

_CONSTANTS = {"true": True, "false": False, "null": None}
_FUNCTIONS = {"len": len}
_COMPARE = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
            ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
            ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}
_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.Mod: operator.mod}


class ConditionError(StepError):
    """Raised when a condition is invalid or cannot be evaluated."""


def parse(expression: str) -> ast.Expression:
    """Parses and checks `expression` (raises `ConditionError` if it uses anything not allowed)."""
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as e:
        raise ConditionError(f"invalid condition {expression!r}: {e.msg}") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if not (isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS
                    and len(node.args) == 1 and not node.keywords):
                raise ConditionError(f"condition {expression!r}: only len(x) can be called")
        elif isinstance(node, ast.Subscript):
            if not isinstance(node.slice, ast.Constant):
                raise ConditionError(f"condition {expression!r}: indexes must be literals")
        elif not isinstance(node, (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp,
                                   ast.Not, ast.USub, ast.Compare, ast.BinOp, ast.Constant,
                                   ast.Name, ast.Attribute, ast.List, ast.Tuple, ast.Load,
                                   *_COMPARE, *_BINARY)):
            raise ConditionError(f"condition {expression!r}: "
                                 f"{type(node).__name__} is not allowed")
    return tree


def _path(node: ast.AST) -> str | None:
    """Dotted reference path of a `name.key[0]...` node, or None if it is not one."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _path(node.value)
        return base and f"{base}.{node.attr}"
    if isinstance(node, ast.Subscript):
        base = _path(node.value)
        return base and f"{base}.{node.slice.value}"
    return None


def _is_reference(node: ast.Name) -> bool:
    return node.id not in _CONSTANTS and node.id not in _FUNCTIONS


def _is_history(node: ast.AST) -> bool:
    """`history.<step id>` node."""
    return (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == HISTORY_REF)


def references(expression: str) -> set[str]:
    """Names (step ids, `input`, `previous`, `history`) referenced by `expression`; for
    `history.x`, the step id `x`."""
    refs = set()
    for n in ast.walk(parse(expression)):
        if isinstance(n, ast.Name) and _is_reference(n):
            refs.add(n.id)
        elif _is_history(n):
            refs.add(n.attr)
    return refs


def rename(expression: str, old: str, new: str) -> str:
    """`expression` with its references to `old` pointing to `new`."""
    tree = parse(expression)
    changed = False
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n.id == old:
            n.id, changed = new, True
        elif _is_history(n) and n.attr == old:
            n.attr, changed = new, True
    return ast.unparse(tree) if changed else expression


def evaluate(expression: str, context: Context) -> bool:
    """Truth value of `expression` in `context` (raises `ConditionError` on failure)."""
    return bool(value(expression, context))


def value(expression: str, context: Context) -> Any:
    """Value of `expression` in `context` (raises `ConditionError` on failure)."""
    def ev(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name) and node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)):
            path = _path(node)
            if path is None:
                raise ConditionError(f"condition {expression!r}: unsupported reference")
            return lookup(path, context)
        if isinstance(node, (ast.List, ast.Tuple)):
            return [ev(e) for e in node.elts]
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                return all(ev(v) for v in node.values)
            return any(ev(v) for v in node.values)
        if isinstance(node, ast.UnaryOp):
            value = ev(node.operand)
            return (not value) if isinstance(node.op, ast.Not) else -value
        if isinstance(node, ast.BinOp):
            return _BINARY[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.Compare):
            left = ev(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                right = ev(comparator)
                if not _COMPARE[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.Call):
            return _FUNCTIONS[node.func.id](ev(node.args[0]))
        raise ConditionError(f"condition {expression!r}: {type(node).__name__} is not allowed")

    try:
        return ev(parse(expression))
    except TemplateError as e:
        raise ConditionError(f"condition {expression!r}: {e}") from None
    except (TypeError, ValueError, ZeroDivisionError) as e:
        raise ConditionError(f"condition {expression!r}: {e}") from None
