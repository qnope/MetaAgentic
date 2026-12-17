"""JSON helpers: find the JSON in the answer of a model and check it against a schema."""
from __future__ import annotations

import json
import re

from jsonschema.validators import validator_for

_WHOLE_TEXT_IN_CODE_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def validate(value, schema) -> list[str]:
    """The error messages of `value` checked against `schema` (an empty list when it
    matches). Each message starts with where the error is: `$.items[0].name: ...`.

    Raises `jsonschema.SchemaError` if `schema` is not itself a valid schema."""
    validator_class = validator_for(schema)
    validator_class.check_schema(schema)
    errors = list(validator_class(schema).iter_errors(value))
    errors.sort(key=_sort_key_of_error)
    return [f"{_location_of(error.absolute_path)}: {error.message}" for error in errors]


def _sort_key_of_error(error) -> list[str]:
    return [str(path_part) for path_part in error.path]


def _location_of(path) -> str:
    """Where a value is in a JSON document: `$` followed by `.key` or `[index]` parts."""
    location = "$"
    for path_part in path:
        if isinstance(path_part, int):
            location += f"[{path_part}]"
        else:
            location += f".{path_part}"
    return location


def extract_json(text: str):
    """The JSON value written in the answer of a model. A code fence around it and prose
    before or after it are accepted.

    Raises ValueError when no JSON value can be found."""
    text = text.strip()
    code_fence = _WHOLE_TEXT_IN_CODE_FENCE.match(text)
    if code_fence:
        text = code_fence.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Prose around the JSON: try to read a value from each `{` or `[` of the text.
    decoder = json.JSONDecoder()
    for position, character in enumerate(text):
        if character not in "{[":
            continue
        try:
            json_value, _end_position = decoder.raw_decode(text[position:])
        except json.JSONDecodeError:
            continue
        return json_value
    raise ValueError("no valid JSON found in the answer")
