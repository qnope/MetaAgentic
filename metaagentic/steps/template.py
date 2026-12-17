"""References to step outputs in a text (a prompt): `{{plan}}`, `{{review.score}}`.

A reference is `{{name.key.sub}}`. `name` is one of:
- the id of a step of the same workflow: the latest data that step passed on;
- `input`: the input of the workflow;
- `previous`: the input of the current step (what the previous step passed on);
- `history`: `{{history.answer}}` is the list of all the data step `answer` passed on so
  far, oldest first (empty before it runs).
The keys after the name go into dicts, and into lists by index (`{{review.items.0}}`).

How a value is written in the text: see `to_text`.

A missing value (step not run yet, absent key) is an error, unless the reference ends with
`?` (`{{review.comments?}}`): it is then replaced by nothing.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from .base import OUTPUT_KEY, Data, StepError

# What references read: the latest output of each step by id, plus `input`, `previous`
# and `history`.
Context = dict[str, Any]

# Line introducing the attached files in a rendered prompt. It asks the agent to open them:
# the agent reads them with its own tools.
ATTACHED_HEADER = "Attached files (open and look at each one before answering):"
# Key of the files attached to a text output (an `ask_user` answer: {"output", "files"}).
FILES_KEY = "files"

# Names a reference can start with that are not step ids (so no step can use them as id).
INPUT_REF = "input"
PREVIOUS_REF = "previous"
HISTORY_REF = "history"
RESERVED = frozenset({INPUT_REF, PREVIOUS_REF, HISTORY_REF})

_NAME_PATTERN = r"[A-Za-z_][\w-]*"
_KEYS_PATTERN = r"(?:\.[\w-]+)*"
_REFERENCE_PATTERN = re.compile(
    r"\{\{\s*(" + _NAME_PATTERN + r")(" + _KEYS_PATTERN + r")\s*(\?)?\s*\}\}")


class TemplateError(StepError):
    """Raised when a reference cannot be resolved."""


@dataclass
class Reference:
    """One `{{name.key.sub?}}` found in a text."""
    whole_text: str    # "{{name.key.sub?}}"
    name: str          # "name"
    keys: str          # ".key.sub" (empty when there is no key)
    is_optional: bool  # whether it ends with "?"

    @property
    def path(self) -> str:
        return self.name + self.keys

    @property
    def is_history_of_a_step(self) -> bool:
        return self.name == HISTORY_REF and self.keys != ""

    @property
    def referenced_name(self) -> str:
        """The name the workflow must know: for `history.answer.0`, the step `answer`."""
        if self.is_history_of_a_step:
            return self.keys_as_list[0]
        return self.name

    @property
    def keys_as_list(self) -> list[str]:
        return self.keys[1:].split(".") if self.keys else []


def _reference_of(match: re.Match) -> Reference:
    return Reference(whole_text=match.group(0), name=match.group(1), keys=match.group(2),
                     is_optional=match.group(3) is not None)


def find_references(text: str) -> list[Reference]:
    """Every reference of `text`, in order."""
    return [_reference_of(match) for match in _REFERENCE_PATTERN.finditer(text or "")]


def default_context(input: Data) -> Context:
    """Context of a step run on its own (outside a workflow)."""
    return {INPUT_REF: input, PREVIOUS_REF: input}


def references(text: str) -> set[str]:
    """Names (step ids, `input`, `previous`, `history`) referenced by `text`. For
    `{{history.x}}`, the name is the step id `x`."""
    return {reference.referenced_name for reference in find_references(text)}


def rename(text: str, old: str, new: str) -> str:
    """`text` with its references to `old` pointing to `new`."""
    def renamed_reference(match: re.Match) -> str:
        reference = _reference_of(match)
        if reference.referenced_name != old:
            return reference.whole_text
        question_mark = "?" if reference.is_optional else ""
        if reference.is_history_of_a_step:
            keys_after_the_step = reference.keys_as_list[1:]
            new_path = ".".join([HISTORY_REF, new, *keys_after_the_step])
        else:
            new_path = new + reference.keys
        return "{{" + new_path + question_mark + "}}"
    return _REFERENCE_PATTERN.sub(renamed_reference, text)


def lookup(path: str, context: Context) -> Any:
    """The value at the dotted `path` (`name.key.sub`); raises `TemplateError` if there
    is none."""
    name, *keys = path.split(".")
    if name not in context:
        raise TemplateError(f"{{{{{path}}}}}: no value for {name!r} (step not run yet?)")
    value = context[name]
    for key in keys:
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and key.isdigit() and int(key) < len(value):
            value = value[int(key)]
        else:
            raise TemplateError(f"{{{{{path}}}}}: no key {key!r}")
    return value


def to_text(value: Any) -> str:
    """How a referenced value is written in a text:
    - a string: as it is;
    - a dict holding a string `output`: that text, followed by the paths of its attached
      `files` when it has some (an `ask_user` answer);
    - a dict holding only `output` (e.g. a list item, {"output": 3}): that value;
    - anything else: as JSON."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get(OUTPUT_KEY), str):
        output_text = value[OUTPUT_KEY]
        files = _files_of(value)
        if not files:
            return output_text
        file_lines = [f"- {file}" for file in files]
        listing = ATTACHED_HEADER + "\n" + "\n".join(file_lines)
        return f"{output_text}\n\n{listing}" if output_text else listing
    if isinstance(value, dict) and list(value) == [OUTPUT_KEY]:
        return to_text(value[OUTPUT_KEY])
    return json.dumps(value, indent=2, ensure_ascii=False)


def _files_of(value: dict) -> list[str]:
    """The paths under `files` of a dict holding a text `output` (else an empty list)."""
    files = value.get(FILES_KEY)
    if not isinstance(value.get(OUTPUT_KEY), str) or not isinstance(files, list):
        return []
    return [file for file in files if isinstance(file, str)]


def _without_duplicates(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def attached_files(value: Any) -> list[str]:
    """Paths of the files attached anywhere inside `value`, without duplicates: the `files`
    of each dict holding a text `output` and a list `files` (an `ask_user` answer)."""
    return _without_duplicates(_all_attached_files(value))


def _all_attached_files(value: Any) -> list[str]:
    found_files: list[str] = []
    if isinstance(value, dict):
        found_files.extend(_files_of(value))
        for inner_value in value.values():
            found_files.extend(_all_attached_files(inner_value))
    elif isinstance(value, list):
        for inner_value in value:
            found_files.extend(_all_attached_files(inner_value))
    return found_files


def referenced_files(text: str, context: Context) -> list[str]:
    """The `attached_files` of the values `text` references (missing values are skipped)."""
    found_files: list[str] = []
    for reference in find_references(text):
        try:
            referenced_value = lookup(reference.path, context)
        except TemplateError:
            continue
        found_files.extend(attached_files(referenced_value))
    return _without_duplicates(found_files)


def render(text: str, context: Context) -> tuple[str, bool]:
    """Returns (`text` with each reference replaced by its value, whether it had any
    reference)."""
    def value_text(match: re.Match) -> str:
        reference = _reference_of(match)
        try:
            return to_text(lookup(reference.path, context))
        except TemplateError:
            if reference.is_optional:
                return ""
            raise
    has_references = _REFERENCE_PATTERN.search(text) is not None
    return _REFERENCE_PATTERN.sub(value_text, text), has_references
