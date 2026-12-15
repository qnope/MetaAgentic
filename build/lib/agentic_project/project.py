"""Core of the library: projects, tasks and their persistence."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .errors import CyclicDependencyError, InvalidProjectError, SpecAlreadyExistsError
from .storage import read_text, validate, write_atomic
from .task import DONE, Task

ENV_ROOT = "AGENTIC_PROJECTS_PATH"

SPEC_NOT_CREATED = "NotCreated"
SPEC_DRAFT = "Draft"
SPEC_APPROVED = "Approved"


def projects_root() -> Path:
    env = os.environ.get(ENV_ROOT)
    return Path(env).expanduser() if env else Path.home() / "AgenticProjects"


class Project:
    """A handle on a project directory.

    The handle holds no state of its own: every read goes to `project.json`
    (validated each time) and every change is a read-modify-write of it, so
    several handles on the same project always agree with the disk.
    """

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    # -- paths -------------------------------------------------------------
    @property
    def path(self) -> Path:
        return self._path

    @property
    def _json_path(self) -> Path:
        return self._path / "project.json"

    @property
    def _spec_path(self) -> Path:
        return self._path / "spec.md"

    def _task_path(self, index: int) -> Path:
        return self._path / "tasks" / f"task_{index}.md"

    # -- persistence -------------------------------------------------------
    def _read(self) -> dict:
        try:
            data = json.loads(read_text(self._json_path))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise InvalidProjectError(f"project.json is not valid JSON: {e}") from e
        validate(data)
        return data

    def _save(self, data: dict) -> None:
        validate(data)
        write_atomic(self._json_path, json.dumps(data, indent=2) + "\n")

    def _update_task(self, index: int, state: str) -> None:
        data = self._read()
        data["tasks"][index]["state"] = state
        self._save(data)

    # -- API ---------------------------------------------------------------
    @property
    def name(self) -> str:
        return self._read()["name"]

    @property
    def spec_state(self) -> str:
        return self._read()["spec_state"]

    @property
    def specification(self) -> str | None:
        try:
            return read_text(self._spec_path)
        except FileNotFoundError:
            return None

    def create_specification(self, content: str) -> None:
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        if self._spec_path.exists():
            raise SpecAlreadyExistsError(f"{self._spec_path} already exists")
        data = self._read()
        data["spec_state"] = SPEC_DRAFT
        validate(data)
        write_atomic(self._spec_path, content)
        self._save(data)

    def approve_specification(self) -> None:
        # Check the file rather than spec_state, which may lag behind it
        # after an interrupted create_specification().
        if not self._spec_path.exists():
            raise ValueError("No specification to approve")
        data = self._read()
        data["spec_state"] = SPEC_APPROVED
        self._save(data)

    def create_task(
        self, content: str, depends_on: list[int] | None = None, name: str | None = None
    ) -> Task:
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        if name is not None and not isinstance(name, str):
            raise TypeError("name must be a string")
        data = self._read()
        depends = list(depends_on or [])
        index = len(data["tasks"])
        for d in depends:
            if isinstance(d, bool) or not isinstance(d, int):
                raise TypeError("depends_on must contain integers")
            if d == index:
                raise CyclicDependencyError("A task cannot depend on itself")
            if d < 0 or d > index:
                raise CyclicDependencyError(f"Unknown task index {d}")
        depends = sorted(set(depends))
        if name is None:
            first = next((l.strip() for l in content.splitlines() if l.strip()), "")
            name = first.lstrip("#").strip() or f"Task {index}"
        data["tasks"].append({"name": name, "state": "Todo", "depends_on": depends})
        validate(data)  # reject before the task file is written
        write_atomic(self._task_path(index), content)
        self._save(data)
        return Task(self, index)

    @property
    def tasks(self) -> list[Task]:
        return [Task(self, i) for i in range(len(self._read()["tasks"]))]

    @property
    def available_tasks(self) -> list[Task]:
        ts = self._read()["tasks"]
        return [
            Task(self, i)
            for i, t in enumerate(ts)
            if t["state"] != DONE and all(ts[d]["state"] == DONE for d in t["depends_on"])
        ]

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Project) and other._path == self._path

    def __hash__(self) -> int:
        return hash(self._path)

    def __repr__(self) -> str:
        return f"Project({self._path.name!r})"


def create_or_get_project(name: str) -> Project:
    if (
        not isinstance(name, str)
        or not name
        or name in (".", "..")
        or "/" in name
        or "\\" in name
        or "\0" in name
    ):
        raise ValueError(f"Invalid project name: {name!r}")
    path = projects_root() / name
    project = Project(path)
    if (path / "project.json").exists():
        project._read()  # validate now so a corrupt project fails here
        return project
    # A spec.md left over without project.json (interrupted creation, manual
    # deletion) is still a spec: don't claim it was never created.
    spec_state = SPEC_DRAFT if project._spec_path.exists() else SPEC_NOT_CREATED
    (path / "tasks").mkdir(parents=True, exist_ok=True)
    project._save({"name": name, "spec_state": spec_state, "tasks": []})
    return project
