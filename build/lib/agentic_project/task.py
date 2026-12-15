from __future__ import annotations

from typing import TYPE_CHECKING

from .errors import TaskDoneError
from .storage import read_text

if TYPE_CHECKING:
    from .project import Project

DONE = "Done"


class Task:
    """A view on one task of a project; reads and writes go through the project."""

    def __init__(self, project: Project, index: int) -> None:
        self._project = project
        self._index = index

    def _data(self) -> dict:
        return self._project._read()["tasks"][self._index]

    @property
    def index(self) -> int:
        return self._index

    @property
    def name(self) -> str:
        return self._data()["name"]

    @property
    def state(self) -> str:
        return self._data()["state"]

    @property
    def depends_on(self) -> list[int]:
        return list(self._data()["depends_on"])

    @property
    def is_done(self) -> bool:
        return self.state == DONE

    @property
    def content(self) -> str:
        return read_text(self._project._task_path(self._index))

    def change_state(self, state: str) -> None:
        if not isinstance(state, str):
            raise TypeError("state must be a string")
        if state == DONE:
            raise ValueError("Use mark_as_done() to set the Done state")
        if self.is_done:
            raise TaskDoneError(f"Task {self._index} is Done")
        self._project._update_task(self._index, state)

    def mark_as_done(self) -> None:
        self._project._update_task(self._index, DONE)

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Task)
            and other._project == self._project
            and other._index == self._index
        )

    def __hash__(self) -> int:
        return hash((self._project, self._index))

    def __repr__(self) -> str:
        t = self._data()
        return f"Task({self._index}, {t['name']!r}, state={t['state']!r})"
