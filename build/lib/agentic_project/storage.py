"""Schema validation and file helpers shared by Project and Task."""
from __future__ import annotations

import json
import os
import uuid
from functools import lru_cache
from importlib import resources
from pathlib import Path

import jsonschema

from .errors import CyclicDependencyError, InvalidProjectError


@lru_cache(maxsize=None)
def _validator() -> jsonschema.protocols.Validator:
    text = resources.files(__package__).joinpath("project.schema.json").read_text("utf-8")
    schema = json.loads(text)
    cls = jsonschema.validators.validator_for(schema)
    cls.check_schema(schema)
    return cls(schema)


def validate(data: dict) -> None:
    try:
        _validator().validate(data)
    except jsonschema.ValidationError as e:
        raise InvalidProjectError(f"Invalid project.json: {e.message}") from e
    check_acyclic(data["tasks"])


def check_acyclic(tasks: list[dict]) -> None:
    n = len(tasks)
    for i, t in enumerate(tasks):
        for d in t["depends_on"]:
            # JSON Schema's "integer" accepts 1.0; indexes must be real ints.
            if isinstance(d, bool) or not isinstance(d, int):
                raise InvalidProjectError(f"Task {i} has a non-integer dependency {d!r}")
            if not 0 <= d < n:
                raise CyclicDependencyError(f"Task {i} depends on unknown task {d}")
    state = [0] * n  # 0 = unvisited, 1 = in progress, 2 = done
    for start in range(n):
        if state[start]:
            continue
        stack = [(start, iter(tasks[start]["depends_on"]))]
        state[start] = 1
        while stack:
            node, it = stack[-1]
            for dep in it:
                if state[dep] == 1:
                    raise CyclicDependencyError(f"Dependency cycle involving task {dep}")
                if state[dep] == 0:
                    state[dep] = 1
                    stack.append((dep, iter(tasks[dep]["depends_on"])))
                    break
            else:
                state[node] = 2
                stack.pop()


def read_text(path: Path) -> str:
    """Read a UTF-8 file without newline translation (round-trips write_atomic)."""
    return path.read_bytes().decode("utf-8")


def write_atomic(path: Path, text: str) -> None:
    """Durably replace `path` with `text` (UTF-8, newlines written as given)."""
    data = text.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    # os.open with 0o666 lets the umask apply, unlike mkstemp's fixed 0o600.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
