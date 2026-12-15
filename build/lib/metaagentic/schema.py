"""JSON helpers: extract JSON from model answers and validate it with `jsonschema`."""
from __future__ import annotations

import json
import re

from jsonschema.validators import validator_for


def validate(value, schema) -> list[str]:
    """Return error messages (empty when `value` matches `schema`).

    Raises `jsonschema.SchemaError` if `schema` is not itself a valid schema.
    """
    cls = validator_for(schema)
    cls.check_schema(schema)
    errors = sorted(cls(schema).iter_errors(value), key=lambda e: list(map(str, e.path)))
    return [f"${''.join(f'[{p}]' if isinstance(p, int) else f'.{p}' for p in e.absolute_path)}"
            f": {e.message}" for e in errors]


def extract_json(text: str):
    """Parse JSON from a model answer, tolerating code fences and surrounding prose.

    Raises ValueError when no JSON value can be found.
    """
    text = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch in "{[":
            try:
                return decoder.raw_decode(text[i:])[0]
            except json.JSONDecodeError:
                continue
    raise ValueError("no valid JSON found in the answer")
