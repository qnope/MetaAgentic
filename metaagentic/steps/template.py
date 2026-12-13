"""References to step outputs in text (prompts): `{{plan}}`, `{{review.score}}`, `{{input.x}}`.

A reference is `{{name.key.sub}}`: `name` is the id of a step of the same workflow (its latest
output, the data it passed on), `input` (the workflow's input) or `previous` (the input of the
current step, i.e. what the previous step passed on). Keys go into dicts (and lists, by index).
A dict holding a string `output` renders as that text, other non-string values as JSON.

A missing value (step not run yet, absent key) is an error, unless the reference ends with `?`
(`{{review.comments?}}`), which renders it as an empty string. Unknown step ids are rejected
when the workflow is loaded.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .base import OUTPUT_KEY, Data, StepError

#: Latest output of each step (by id), plus `input` and `previous`.
Context = dict[str, Any]

#: Reference names that are not step ids (so they cannot be used as step ids).
INPUT_REF = "input"
PREVIOUS_REF = "previous"
RESERVED = frozenset({INPUT_REF, PREVIOUS_REF})

_NAME = r"[A-Za-z_][\w-]*"
_REF = re.compile(r"\{\{\s*(" + _NAME + r")((?:\.[\w-]+)*)\s*(\?)?\s*\}\}")

_MISSING = object()


class TemplateError(StepError):
    """Raised when a reference cannot be resolved."""


def default_context(input: Data) -> Context:
    """Context of a step run on its own (outside a workflow)."""
    return {INPUT_REF: input, PREVIOUS_REF: input}


def references(text: str) -> set[str]:
    """Names (step ids, `input`, `previous`) referenced by `text`."""
    return {m.group(1) for m in _REF.finditer(text or "")}


def rename(text: str, old: str, new: str) -> str:
    """`text` with the references to `old` pointing to `new`."""
    def sub(m: re.Match) -> str:
        if m.group(1) != old:
            return m.group(0)
        return "{{" + new + m.group(2) + (m.group(3) or "") + "}}"
    return _REF.sub(sub, text)


def lookup(path: str, context: Context) -> Any:
    """Value at the dotted `path` (`name.key.sub`), or raises `TemplateError`."""
    name, *keys = path.split(".")
    value = context.get(name, _MISSING)
    if value is _MISSING:
        raise TemplateError(f"{{{{{path}}}}}: no value for {name!r} (step not run yet?)")
    for key in keys:
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and key.isdigit() and int(key) < len(value):
            value = value[int(key)]
        else:
            raise TemplateError(f"{{{{{path}}}}}: no key {key!r}")
    return value


def to_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get(OUTPUT_KEY), str):
        return value[OUTPUT_KEY]
    return json.dumps(value, indent=2, ensure_ascii=False)


def render(text: str, context: Context) -> tuple[str, bool]:
    """Returns (`text` with its references replaced, whether it had any)."""
    used = False

    def sub(m: re.Match) -> str:
        nonlocal used
        used = True
        path = m.group(1) + m.group(2)
        try:
            return to_text(lookup(path, context))
        except TemplateError:
            if m.group(3):
                return ""
            raise
    return _REF.sub(sub, text), used
