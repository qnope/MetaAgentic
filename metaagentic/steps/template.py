"""References to step outputs in text (prompts): `{{plan}}`, `{{review.score}}`, `{{input.x}}`.

A reference is `{{name.key.sub}}`: `name` is the id of a step of the same workflow (its latest
output, the data it passed on), `input` (the workflow's input), `previous` (the input of the
current step, i.e. what the previous step passed on) or `history`: `{{history.answer}}` is the
list of every output step `answer` passed on so far, oldest first (empty before it runs), e.g.
to gather all the answers of a question/answer loop. Keys go into dicts (and lists, by index).
A dict holding a string `output` renders as that text (followed by the paths of its
attached `files`, e.g. an `ask_user` answer, see `attached_files`), a dict holding only
`output` renders as that value, other non-string values as JSON.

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

#: Line introducing the attached files in a rendered prompt: it asks the agent to open them
#: (it reads them with its own tools, e.g. Claude Code's Read, which shows images to the model).
ATTACHED_HEADER = "Attached files (open and look at each one before answering):"
#: Key of the files attached to a text `output` (an `ask_user` answer: `{"output", "files"}`).
FILES_KEY = "files"

#: Reference names that are not step ids (so they cannot be used as step ids).
INPUT_REF = "input"
PREVIOUS_REF = "previous"
#: `history.<step id>`: all the outputs a step passed on, in order (kept by `Workflow.run`).
HISTORY_REF = "history"
RESERVED = frozenset({INPUT_REF, PREVIOUS_REF, HISTORY_REF})

_NAME = r"[A-Za-z_][\w-]*"
_REF = re.compile(r"\{\{\s*(" + _NAME + r")((?:\.[\w-]+)*)\s*(\?)?\s*\}\}")

_MISSING = object()


class TemplateError(StepError):
    """Raised when a reference cannot be resolved."""


def default_context(input: Data) -> Context:
    """Context of a step run on its own (outside a workflow)."""
    return {INPUT_REF: input, PREVIOUS_REF: input}


def _target(name: str, keys: str) -> tuple[str, str]:
    """(referenced name, rest of the path): `history.answer.0` references step `answer`."""
    if name == HISTORY_REF and keys:
        first, _, rest = keys[1:].partition(".")
        return first, "." + rest if rest else ""
    return name, keys


def references(text: str) -> set[str]:
    """Names (step ids, `input`, `previous`, `history`) referenced by `text`; for
    `{{history.x}}`, the step id `x`."""
    return {_target(m.group(1), m.group(2))[0] for m in _REF.finditer(text or "")}


def rename(text: str, old: str, new: str) -> str:
    """`text` with the references to `old` pointing to `new`."""
    def sub(m: re.Match) -> str:
        name, keys = _target(m.group(1), m.group(2))
        if name != old:
            return m.group(0)
        prefix = HISTORY_REF + "." if name != m.group(1) else ""
        return "{{" + prefix + new + keys + (m.group(3) or "") + "}}"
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
        files = _own_files(value)
        if not files:
            return value[OUTPUT_KEY]
        listing = ATTACHED_HEADER + "\n" + "\n".join(f"- {f}" for f in files)
        return f"{value[OUTPUT_KEY]}\n\n{listing}" if value[OUTPUT_KEY] else listing
    if isinstance(value, dict) and list(value) == [OUTPUT_KEY]:  # e.g. a list item: {"output": 3}
        return to_text(value[OUTPUT_KEY])
    return json.dumps(value, indent=2, ensure_ascii=False)


def _own_files(value: dict) -> list[str]:
    files = value.get(FILES_KEY)
    if not isinstance(value.get(OUTPUT_KEY), str) or not isinstance(files, list):
        return []
    return [f for f in files if isinstance(f, str)]


def attached_files(value: Any) -> list[str]:
    """Paths of the files attached anywhere in `value`: the `files` of each dict holding a
    text `output` and a list `files` (an `ask_user` answer), without duplicates."""
    found: list[str] = []

    def walk(v: Any) -> None:
        if isinstance(v, dict):
            found.extend(_own_files(v))
            for item in v.values():
                walk(item)
        elif isinstance(v, list):
            for item in v:
                walk(item)
    walk(value)
    return list(dict.fromkeys(found))


def referenced_files(text: str, context: Context) -> list[str]:
    """`attached_files` of the values `text` references (missing ones are skipped)."""
    found: list[str] = []
    for m in _REF.finditer(text or ""):
        try:
            found += attached_files(lookup(m.group(1) + m.group(2), context))
        except TemplateError:
            pass
    return list(dict.fromkeys(found))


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
