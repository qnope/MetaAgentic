"""Where the designer keeps its workflows on disk."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..workflow import Workflow

VALID_WORKFLOW_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
SIDECAR_FOLDER_NAME = ".ui"


class ApiError(Exception):
    """An error answered to the browser, with its HTTP status code."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Store:
    """The workflows of a directory. The workflow `name` is the file `<directory>/<name>.json`.
    What only the designer needs (the positions of the nodes in the graph and the chat) is
    kept apart, in the "sidecar" file `<directory>/.ui/<name>.json`."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / SIDECAR_FOLDER_NAME).mkdir(exist_ok=True)

    def workflow_file(self, name: str) -> Path:
        if not VALID_WORKFLOW_NAME.match(name) or name.startswith("."):
            raise ApiError(f"invalid workflow name {name!r}")
        return self.root / f"{name}.json"

    def sidecar_file(self, name: str) -> Path:
        # Called for its check: an invalid name raises an error.
        self.workflow_file(name)
        return self.root / SIDECAR_FOLDER_NAME / f"{name}.json"

    def names(self) -> list[str]:
        """The names of the workflows, the most recently changed first."""
        workflow_files = list(self.root.glob("*.json"))
        workflow_files.sort(key=_time_of_last_change, reverse=True)
        return [workflow_file.stem for workflow_file in workflow_files]

    def load(self, name: str) -> Workflow:
        workflow_file = self.workflow_file(name)
        if not workflow_file.exists():
            raise ApiError(f"unknown workflow {name!r}", 404)
        return Workflow.load(workflow_file)

    def save(self, name: str, workflow: Workflow) -> None:
        workflow.save(self.workflow_file(name))

    def create(self, name: str) -> None:
        """Creates the smallest workflow: an initial step leading to a final step."""
        if self.workflow_file(name).exists():
            raise ApiError(f"workflow {name!r} already exists", 409)
        smallest_workflow = Workflow.from_dict({
            "name": name,
            "steps": [{"kind": "initial", "id": "start", "transitions": ["next"]},
                      {"kind": "final", "id": "end"}],
            "transitions": {"start": {"next": "end"}}})
        self.save(name, smallest_workflow)

    def delete(self, name: str) -> None:
        # Called for its check: an unknown workflow raises an error.
        self.load(name)
        self.workflow_file(name).unlink()
        self.sidecar_file(name).unlink(missing_ok=True)

    def load_sidecar(self, name: str) -> dict:
        """`{"positions": {step id: position}, "chat": [messages]}` of a workflow (both
        empty when it has no sidecar file yet)."""
        try:
            sidecar = json.loads(self.sidecar_file(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sidecar = {}
        return {"positions": sidecar.get("positions", {}), "chat": sidecar.get("chat", [])}

    def save_sidecar(self, name: str, sidecar: dict) -> None:
        sidecar_json = json.dumps(sidecar, ensure_ascii=False)
        self.sidecar_file(name).write_text(sidecar_json, encoding="utf-8")


def _time_of_last_change(file: Path) -> float:
    return file.stat().st_mtime
